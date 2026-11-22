# build-firetv.ps1 - builds tvds-firetv.apk without Gradle (aapt2 + javac + d8 + apksigner)
#   powershell -ExecutionPolicy Bypass -File .\build-firetv.ps1
#   powershell -ExecutionPolicy Bypass -File .\build-firetv.ps1 -Install 192.168.1.50   # adb over network to the Fire TV
param([string]$Install = '')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

# the SDK used to live at C:\Android\Sdk; take it from the environment when set,
# otherwise fall back to the per-user install
$sdk = if ($env:ANDROID_SDK_ROOT) { $env:ANDROID_SDK_ROOT }
       elseif ($env:ANDROID_HOME) { $env:ANDROID_HOME }
       else { Join-Path $env:LOCALAPPDATA 'Android\Sdk' }
$bt  = Join-Path $sdk 'build-tools\36.0.0'      # 34.0.0's d8 crashes on JDK 21
$jar = Join-Path $sdk 'platforms\android-35\android.jar'
$jdk = 'C:\Program Files\Microsoft\jdk-21.0.12.101-hotspot'
$adb = Join-Path $sdk 'platform-tools\adb.exe'
$javac   = Join-Path $jdk 'bin\javac.exe'
$keytool = Join-Path $jdk 'bin\keytool.exe'
$jarTool = Join-Path $jdk 'bin\jar.exe'
$versionCode = 2
$versionName = '1.1'

foreach ($p in @($bt, $jar, $javac)) { if (-not (Test-Path $p)) { throw "missing: $p" } }

# 1. assets (index.html is Fire TV specific and lives here; data + player are shared with the phone build)
New-Item -ItemType Directory -Force -Path 'assets' | Out-Null
Copy-Item '..\channels.json' 'assets\channels.json' -Force
Copy-Item '..\hls.min.js'    'assets\hls.min.js'    -Force
Write-Host "[1/8] assets: channels.json + hls.min.js + index.html"

# 2. key - reuse the phone build's debug key if present so both APKs share a signer
$ks = '..\android\debug.keystore'
if (-not (Test-Path $ks)) {
    $ks = 'debug.keystore'
    if (-not (Test-Path $ks)) {
        & $keytool -genkeypair -v -keystore $ks -alias androiddebugkey `
            -keyalg RSA -keysize 2048 -validity 10000 `
            -storepass android -keypass android `
            -dname "CN=Android Debug,O=Android,C=US" | Out-Null
    }
}
Write-Host "[2/8] keystore: $ks"

# 3. compile resources (banner + icon)
if (Test-Path 'res.zip') { Remove-Item 'res.zip' -Force }
& (Join-Path $bt 'aapt2.exe') compile --dir 'res' -o 'res.zip'
if ($LASTEXITCODE -ne 0) { throw 'aapt2 compile failed' }
Write-Host "[3/8] resources compiled"

# 4. link resources + manifest -> unsigned apk
$unsigned = Join-Path $here 'app-unsigned.apk'
if (Test-Path $unsigned) { Remove-Item $unsigned -Force }
& (Join-Path $bt 'aapt2.exe') link -o $unsigned -I $jar `
    --manifest 'AndroidManifest.xml' -A 'assets' -R 'res.zip' --auto-add-overlay `
    --min-sdk-version 22 --target-sdk-version 34 `
    --version-code $versionCode --version-name $versionName
if ($LASTEXITCODE -ne 0) { throw 'aapt2 link failed' }
Write-Host "[4/8] resources linked"

# 5. compile java (Start-Process + one quoted argument string: the paths contain spaces)
if (Test-Path 'classes') { Remove-Item 'classes' -Recurse -Force }
New-Item -ItemType Directory -Force -Path 'classes' | Out-Null
$srcs = @(Get-ChildItem 'src' -Recurse -Filter *.java | ForEach-Object { '"' + $_.FullName + '"' })
$argLine = "-source 8 -target 8 -encoding UTF-8 -nowarn -classpath `"$jar`" -d `"$here\classes`" " + ($srcs -join ' ')
$proc = Start-Process -FilePath $javac -ArgumentList $argLine -Wait -PassThru -NoNewWindow
if ($proc.ExitCode -ne 0) { throw 'javac failed' }
Write-Host "[5/8] java compiled ($($srcs.Count) files)"

# 6. dex
if (Test-Path 'dexout') { Remove-Item 'dexout' -Recurse -Force }
New-Item -ItemType Directory -Force -Path 'dexout' | Out-Null
if (Test-Path 'classes.jar') { Remove-Item 'classes.jar' -Force }
& $jarTool cf 'classes.jar' -C 'classes' .
if ($LASTEXITCODE -ne 0) { throw 'jar failed' }
& (Join-Path $bt 'd8.bat') --lib $jar --min-api 22 --output 'dexout' 'classes.jar'
if ($LASTEXITCODE -ne 0) { throw 'd8 failed' }
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open($unsigned, 'Update')
# aapt2 on Windows stores asset subfolders as 'assets/logos\x.png'; Android only resolves forward slashes
foreach ($e in @($zip.Entries | Where-Object { $_.FullName -like '*\*' })) {
    $fixed = $zip.CreateEntry($e.FullName.Replace('\', '/'), [System.IO.Compression.CompressionLevel]::NoCompression)
    $src = $e.Open(); $dst = $fixed.Open(); $src.CopyTo($dst); $dst.Dispose(); $src.Dispose()
    $e.Delete()
}
$old = $zip.GetEntry('classes.dex')
if ($old) { $old.Delete() }
[System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, (Join-Path $here 'dexout\classes.dex'), 'classes.dex') | Out-Null
$zip.Dispose()
Write-Host "[6/8] dexed + added"

# 7. align + sign
if (Test-Path 'app-aligned.apk') { Remove-Item 'app-aligned.apk' -Force }
& (Join-Path $bt 'zipalign.exe') -f 4 $unsigned 'app-aligned.apk'
if ($LASTEXITCODE -ne 0) { throw 'zipalign failed' }
$out = 'tvds-firetv.apk'
if (Test-Path $out) { Remove-Item $out -Force }
& (Join-Path $bt 'apksigner.bat') sign --ks $ks --ks-pass 'pass:android' `
    --key-pass 'pass:android' --out $out 'app-aligned.apk'
if ($LASTEXITCODE -ne 0) { throw 'apksigner failed' }
New-Item -ItemType Directory -Force -Path '..\release' | Out-Null
Copy-Item $out "..\release\$out" -Force
$size = [math]::Round((Get-Item $out).Length / 1MB, 2)
Write-Host "[7/8] signed -> $out ($size MB), copied to release\"

# 8. optional: sideload onto a Fire TV with ADB debugging on (Settings > My Fire TV > Developer options)
if ($Install) {
    if ($Install -notmatch ':') { $Install = "${Install}:5555" }
    & $adb connect $Install
    & $adb -s $Install install -r $out
    if ($LASTEXITCODE -ne 0) { throw 'adb install failed' }
    & $adb -s $Install shell monkey -p com.tvapp.firetv -c android.intent.category.LEANBACK_LAUNCHER 1 | Out-Null
    Write-Host "[8/8] installed + launched on $Install"
} else {
    Write-Host "[8/8] skip install (pass -Install <fire-tv-ip> to sideload)"
}
