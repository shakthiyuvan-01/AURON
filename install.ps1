# Install the newest AURON release on Windows. Paste this into PowerShell (no admin needed):
#
#     irm https://raw.githubusercontent.com/shakthiyuvan-01/AURON/main/install.ps1 | iex
#
# It downloads AURON-Setup.exe from the latest GitHub release, checks its SHA-256 and runs it
# with a progress window. Running it again upgrades AURON and keeps your keys and memory.
#
# Smart App Control blocks AURON-Setup.exe because it isn't signed yet. When it is on, this
# runs Install-AURON.ps1 instead, which installs AURON from its source code.
#
# Everything is inside & { } so that no setting or variable stays behind in the user's window.
# "exit" is never used, because under iex it would close that window. Keep this file ASCII.

& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is very slow with its own bar

    $repo  = 'shakthiyuvan-01/AURON'
    $name  = 'AURON-Setup.exe'
    $page  = "https://github.com/$repo/releases/latest"
    $other = "https://raw.githubusercontent.com/$repo/main/Install-AURON.ps1"
    $setup = Join-Path $env:TEMP $name
    $sums  = Join-Path $env:TEMP 'AURON-SHA256SUMS.txt'

    Write-Host ''
    Write-Host 'AURON installer' -ForegroundColor Cyan
    Write-Host ''

    # 1 = on, 2 = evaluating (doesn't block), 0 = off
    $policy = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy' -ErrorAction SilentlyContinue
    if ($policy.VerifiedAndReputablePolicyState -eq 1) {
        Write-Host 'Smart App Control is on and would block the normal installer.' -ForegroundColor Yellow
        Write-Host 'Installing AURON from its source code instead.' -ForegroundColor Yellow
        Invoke-RestMethod $other | Invoke-Expression
        return
    }

    try {
        Write-Host '[1/4] Finding the newest version...'
        $release = Invoke-RestMethod "https://api.github.com/repos/$repo/releases/latest"
        $asset = $release.assets | Where-Object { $_.name -eq $name }
        if (-not $asset) { throw "The latest release has no $name." }
        Write-Host "      $($release.name)" -ForegroundColor Green

        Write-Host ('[2/4] Downloading {0} ({1:N0} MB)...' -f $name, ($asset.size / 1MB))
        if (Get-Command curl.exe -ErrorAction SilentlyContinue) {
            & curl.exe -fL --retry 3 --progress-bar -o $setup $asset.browser_download_url
            if ($LASTEXITCODE -ne 0) { throw "The download failed (curl error $LASTEXITCODE)." }
        } else {
            Invoke-WebRequest -UseBasicParsing $asset.browser_download_url -OutFile $setup
        }

        Write-Host '[3/4] Checking the download...'
        $expected = $null
        $sumsAsset = $release.assets | Where-Object { $_.name -eq 'SHA256SUMS.txt' }
        if ($sumsAsset) {
            Invoke-WebRequest -UseBasicParsing $sumsAsset.browser_download_url -OutFile $sums
            foreach ($line in Get-Content $sums) {
                $hash, $file = $line.Trim() -split '\s+\*?', 2
                if ($file -eq $name) { $expected = $hash }
            }
            if (-not $expected) { throw "SHA256SUMS.txt does not list $name." }
        }
        if (-not $expected) {
            Write-Host '      This release has no checksum file, so this check was skipped.' -ForegroundColor Yellow
        } elseif ((Get-FileHash $setup -Algorithm SHA256).Hash -ne $expected) {
            throw 'The download is damaged or was changed (its SHA-256 does not match), so it was not run.'
        } else {
            Write-Host '      SHA-256 matches.' -ForegroundColor Green
        }

        Write-Host '[4/4] Installing. This also downloads the offline voice and a browser (about 500 MB)...'
        try {
            $run = Start-Process $setup -ArgumentList '/SILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait -PassThru
        } catch {
            throw "Windows did not let the installer start: $($_.Exception.Message)`nTry this instead: irm $other | iex`n"
        }
        if ($run.ExitCode -ne 0) { throw "The installer stopped with code $($run.ExitCode)." }

        Write-Host ''
        Write-Host 'AURON is installed. Open it from the Start menu or the AURON icon on your desktop.' -ForegroundColor Green
    } catch {
        Write-Host ''
        Write-Host "AURON was not installed. $($_.Exception.Message)" -ForegroundColor Red
        Write-Host "Run the line again, or download $name yourself: $page" -ForegroundColor Red
    } finally {
        Remove-Item $setup, $sums -Force -ErrorAction SilentlyContinue
    }
}
