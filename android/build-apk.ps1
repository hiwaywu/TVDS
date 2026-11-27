# build-apk.ps1 - builds tvapp.apk (phone / tablet) without Gradle (aapt2 + javac + d8 + apksigner)
#   powershell -ExecutionPolicy Bypass -File .\build-apk.ps1
#   powershell -ExecutionPolicy Bypass -File .\build-apk.ps1 -Install          # adb install -r onto the phone
# (build-apk.sh does the same on Linux / macOS)
param([switch]$Install)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

$sdk = $env:ANDROID_HOME
if (-not $sdk) { $sdk = $env:ANDROID_SDK_ROOT }
if (-not $sdk -and (Test-Path "$env:LOCALAPPDATA\Android\Sdk")) { $sdk = "$env:LOCALAPPDATA\Android\Sdk" }
if (-not $sdk -and (Test-Path 'C:\Android\Sdk')) { $sdk = 'C:\Android\Sdk' }
if (-not $sdk) { throw 'Android SDK not found: set ANDROID_HOME or install it in %LOCALAPPDATA%\Android\Sdk' }

# newest installed build-tools (34.0.0's d8 crashes on JDK 21, so 36+ is preferred)
$btRoot = Join-Path $sdk 'build-tools'
$btName = Get-ChildItem $btRoot -Directory | Sort-Object Name -Descending | Select-Object -First 1 -ExpandProperty Name
$bt  = Join-Path $btRoot $btName
$jar = Get-ChildItem (Join-Path $sdk 'platforms') -Directory | Sort-Object Name -Descending |
       ForEach-Object { Join-Path $_.FullName 'android.jar' } | Where-Object { Test-Path $_ } |
       Select-Object -First 1
$jdk = $env:JAVA_HOME
if (-not $jdk) { $jdk = 'C:\Program Files\Microsoft\jdk-21.0.12.101-hotspot' }
$javac   = Join-Path $jdk 'bin\javac.exe'
$keytool = Join-Path $jdk 'bin\keytool.exe'
$jarTool = Join-Path $jdk 'bin\jar.exe'
Write-Host "sdk=$sdk build-tools=$btName"

foreach ($p in @($bt, $jar, $javac)) { if (-not (Test-Path $p)) { throw "missing: $p" } }

# 0. native player libraries (Media3 ExoPlayer + FFmpeg audio decoder), pinned in libs.lock
if (-not (Test-Path 'libs\jars') -or -not (Test-Path 'libs\jni')) {
    & python fetch-libs.py
    if ($LASTEXITCODE -ne 0) { throw 'fetch-libs.py failed (needs Python 3 and internet once)' }
}
$libJars = @(Get-ChildItem 'libs\jars' -Filter *.jar | ForEach-Object { $_.FullName })
Write-Host "[0/7] libraries: $($libJars.Count) jars"

# 1. assets: the page (index.html) lives here; catalogue, player and logos are shared with the
#    other builds (logos + logos.json come from the Fire TV app, see firetv/tools/)
New-Item -ItemType Directory -Force -Path 'assets' | Out-Null
Copy-Item '..\channels.json' 'assets\channels.json' -Force
Copy-Item '..\hls.min.js'    'assets\hls.min.js'    -Force
Copy-Item '..\firetv\assets\logos.json' 'assets\logos.json' -Force
if (Test-Path 'assets\logos') { Remove-Item 'assets\logos' -Recurse -Force }
Copy-Item '..\firetv\assets\logos' 'assets\logos' -Recurse -Force
Write-Host "[1/7] assets: index.html + channels.json + hls.min.js + logos"

# 2. keys
if (-not (Test-Path 'debug.keystore')) {
    & $keytool -genkeypair -v -keystore debug.keystore -alias androiddebugkey `
        -keyalg RSA -keysize 2048 -validity 10000 `
        -storepass android -keypass android `
        -dname "CN=Android Debug,O=Android,C=US" | Out-Null
}
Write-Host "[2/7] keystore ready"

# 3. resources + manifest -> unsigned apk
$unsigned = Join-Path $here 'app-unsigned.apk'
if (Test-Path $unsigned) { Remove-Item $unsigned -Force }
# res/ holds the launcher icon (legacy PNGs + the Android 8+ adaptive icon)
$resZip = Join-Path $here 'res-compiled.zip'
if (Test-Path $resZip) { Remove-Item $resZip -Force }
& (Join-Path $bt 'aapt2.exe') compile --dir 'res' -o $resZip
if ($LASTEXITCODE -ne 0) { throw 'aapt2 compile failed' }
# version code/name come from AndroidManifest.xml
& (Join-Path $bt 'aapt2.exe') link -o $unsigned -I $jar `
    --manifest 'AndroidManifest.xml' -A 'assets' -R $resZip --auto-add-overlay `
    --min-sdk-version 23 --target-sdk-version 34
if ($LASTEXITCODE -ne 0) { throw 'aapt2 link failed' }
Write-Host "[3/7] resources linked"

# 4. compile  (Start-Process + one quoted argument string: the paths contain spaces)
if (Test-Path 'classes') { Remove-Item 'classes' -Recurse -Force }
New-Item -ItemType Directory -Force -Path 'classes' | Out-Null
$srcs = @(Get-ChildItem 'src' -Recurse -Filter *.java | ForEach-Object { '"' + $_.FullName + '"' })
$cp = (@($jar) + $libJars) -join ';'
$argLine = "-source 8 -target 8 -encoding UTF-8 -nowarn -classpath `"$cp`" -d `"$here\classes`" " + ($srcs -join ' ')
$proc = Start-Process -FilePath $javac -ArgumentList $argLine -Wait -PassThru -NoNewWindow
if ($proc.ExitCode -ne 0) { throw 'javac failed' }
Write-Host "[4/7] java compiled ($($srcs.Count) files)"

# 5. dex  (d8 wants one jar, not a pile of loose .class files)
if (Test-Path 'dexout') { Remove-Item 'dexout' -Recurse -Force }
New-Item -ItemType Directory -Force -Path 'dexout' | Out-Null
if (Test-Path 'classes.jar') { Remove-Item 'classes.jar' -Force }
& $jarTool cf 'classes.jar' -C 'classes' .
if ($LASTEXITCODE -ne 0) { throw 'jar failed' }
# our classes + every library jar; d8 writes classes2.dex... if it ever passes 64K methods
& (Join-Path $bt 'd8.bat') --lib $jar --min-api 23 --output 'dexout' 'classes.jar' @libJars
if ($LASTEXITCODE -ne 0) { throw 'd8 failed' }
Write-Host "[5/7] dexed"

# 6. put classes.dex inside the apk
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open($unsigned, 'Update')
# aapt2 on Windows stores asset subfolders as 'assets/logos\x.png'; Android only resolves forward slashes
foreach ($e in @($zip.Entries | Where-Object { $_.FullName -like '*\*' })) {
    $fixed = $zip.CreateEntry($e.FullName.Replace('\', '/'), [System.IO.Compression.CompressionLevel]::NoCompression)
    $src = $e.Open(); $dst = $fixed.Open(); $src.CopyTo($dst); $dst.Dispose(); $src.Dispose()
    $e.Delete()
}
foreach ($dex in @(Get-ChildItem 'dexout' -Filter 'classes*.dex')) {
    $old = $zip.GetEntry($dex.Name)
    if ($old) { $old.Delete() }
    [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $dex.FullName, $dex.Name) | Out-Null
}
# the FFmpeg decoder's native library, one per CPU type (entry names need forward slashes)
foreach ($so in @(Get-ChildItem 'libs\jni' -Recurse -Filter *.so)) {
    $entry = 'lib/' + $so.Directory.Name + '/' + $so.Name
    [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $so.FullName, $entry) | Out-Null
}
$zip.Dispose()
Write-Host "[6/7] dex + native libraries added"

# 7. align + sign
if (Test-Path 'app-aligned.apk') { Remove-Item 'app-aligned.apk' -Force }
& (Join-Path $bt 'zipalign.exe') -f 4 $unsigned 'app-aligned.apk'
if ($LASTEXITCODE -ne 0) { throw 'zipalign failed' }
if (Test-Path 'tvapp.apk') { Remove-Item 'tvapp.apk' -Force }
& (Join-Path $bt 'apksigner.bat') sign --ks 'debug.keystore' --ks-pass 'pass:android' `
    --key-pass 'pass:android' --out 'tvapp.apk' 'app-aligned.apk'
if ($LASTEXITCODE -ne 0) { throw 'apksigner failed' }
New-Item -ItemType Directory -Force -Path '..\release' | Out-Null
Copy-Item 'tvapp.apk' '..\release\tvapp.apk' -Force

$size = [math]::Round((Get-Item 'tvapp.apk').Length / 1MB, 2)
Write-Host "[7/7] signed -> tvapp.apk ($size MB), copied to release\"
& (Join-Path $bt 'apksigner.bat') verify --print-certs 'tvapp.apk' | Select-Object -First 2

if ($Install) {
    $adb = Join-Path $sdk 'platform-tools\adb.exe'
    & $adb install -r 'tvapp.apk'
    if ($LASTEXITCODE -ne 0) {
        Write-Host "install failed - if the old app was signed with another key: adb uninstall com.tvapp.player"
        throw 'adb install failed'
    }
}
