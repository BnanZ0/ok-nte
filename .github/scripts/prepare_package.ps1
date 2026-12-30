$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true

# PyAppify Action v1.1.11 reuses these two binaries but still runs tauri bundle for setup.
$project = Join-Path $env:RUNNER_TEMP 'p'
git clone --depth 1 --branch $env:PYAPPIFY_VERSION https://github.com/ok-oldking/pyappify.git $project
$tauri = "$project/src-tauri"
$bin = New-Item -ItemType Directory -Path "$tauri/target/release" -Force
gh release download $env:PYAPPIFY_VERSION --repo ok-oldking/pyappify -p pyappify-builder.exe -D $bin.FullName
Copy-Item "$env:RUNNER_TEMP/launcher/ok-nte.exe" "$bin/ok-nte.exe"
Copy-Item icons/* "$tauri/icons" -Recurse -Force
$conf = (Get-Content "$tauri/tauri.conf.json" -Raw).Replace('"pyappify"', '"ok-nte"') | ConvertFrom-Json
$conf.version = $env:PYAPPIFY_VERSION.TrimStart('v')
$conf.bundle.windows.nsis | Add-Member compression lzma -Force
$conf | ConvertTo-Json -Depth 32 | Set-Content "$tauri/tauri.conf.json"
(Get-Content "$tauri/Cargo.toml" -Raw).Replace('name = "pyappify"', 'name = "ok-nte"') | Set-Content "$tauri/Cargo.toml"
Push-Location $project
try { pnpm install --frozen-lockfile --ignore-scripts } finally { Pop-Location }
