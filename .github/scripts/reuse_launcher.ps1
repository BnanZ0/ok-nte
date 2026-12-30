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
"exe-path=$exe" >> $env:GITHUB_OUTPUT
