$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true

$headers = @{}
if (([uri]$env:USE_RELEASE).GetLeftPart([UriPartial]::Authority) -eq $env:GITHUB_API_URL) {
    $headers.Authorization = "Bearer $env:GH_TOKEN"
}
$release = Invoke-RestMethod -Uri $env:USE_RELEASE -Headers $headers
$asset = $release.assets | Where-Object name -eq 'ok-nte-win32.zip' | Select-Object -First 1
if (!$asset) { throw 'Release does not contain ok-nte-win32.zip' }

$dir = Join-Path $env:RUNNER_TEMP 'prepared-launcher'
New-Item -ItemType Directory -Path $dir -Force | Out-Null
$url = $asset.browser_download_url
$downloadHeaders = @{}
if ($headers.Authorization -and $asset.url -and ([uri]$asset.url).GetLeftPart([UriPartial]::Authority) -eq $env:GITHUB_API_URL) {
    $url = $asset.url
    $downloadHeaders = @{ Authorization = $headers.Authorization; Accept = 'application/octet-stream' }
}
Invoke-WebRequest -Uri $url -Headers $downloadHeaders -OutFile "$dir/ok-nte-win32.zip"
Expand-Archive -LiteralPath "$dir/ok-nte-win32.zip" -DestinationPath $dir
$exe = "$dir/ok-nte/ok-nte.exe"

# PyAppify Action v1.1.11 reuses these two binaries but still runs tauri bundle for setup.
$project = Join-Path $env:RUNNER_TEMP 'p'
git clone --depth 1 --branch $env:PYAPPIFY_VERSION https://github.com/ok-oldking/pyappify.git $project
$tauri = "$project/src-tauri"
$bin = New-Item -ItemType Directory -Path "$tauri/target/release" -Force
gh release download $env:PYAPPIFY_VERSION --repo ok-oldking/pyappify -p pyappify-builder.exe -D $bin.FullName
Copy-Item $exe "$bin/ok-nte.exe"
Copy-Item icons/* "$tauri/icons" -Recurse -Force
$conf = (Get-Content "$tauri/tauri.conf.json" -Raw).Replace('"pyappify"', '"ok-nte"') | ConvertFrom-Json
$conf.version = $env:PYAPPIFY_VERSION.TrimStart('v')
$conf.bundle.windows.nsis | Add-Member compression lzma -Force
$conf | ConvertTo-Json -Depth 32 | Set-Content "$tauri/tauri.conf.json"
(Get-Content "$tauri/Cargo.toml" -Raw).Replace('name = "pyappify"', 'name = "ok-nte"') | Set-Content "$tauri/Cargo.toml"
Push-Location $project
try { pnpm install --frozen-lockfile --ignore-scripts } finally { Pop-Location }
"exe-path=$bin/ok-nte.exe" >> $env:GITHUB_OUTPUT
