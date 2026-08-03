param(
    [Parameter(Mandatory = $true)]
    [string]$InputPath,

    [Parameter(Mandatory = $true)]
    [string]$OutputPath,

    [Parameter(Mandatory = $true)]
    [ValidateSet("powerpoint", "word", "excel")]
    [string]$Kind,

    [Parameter(Mandatory = $false)]
    [string]$ProcessIdPath = ""
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$utf8Encoding = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8Encoding
$OutputEncoding = $utf8Encoding
$app = $null
$document = $null

Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class OfficeFlowWindowProcess {
    [DllImport("user32.dll")]
    public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);
}
"@

function Write-OfficeProcessId {
    param([object]$Application)
    if ([string]::IsNullOrWhiteSpace($ProcessIdPath) -or $null -eq $Application) {
        return
    }
    try {
        $processId = [uint32]0
        $windowHandle = [IntPtr]$Application.Hwnd
        [void][OfficeFlowWindowProcess]::GetWindowThreadProcessId(
            $windowHandle,
            [ref]$processId
        )
        if ($processId -gt 0) {
            [System.IO.File]::WriteAllText(
                [System.IO.Path]::GetFullPath($ProcessIdPath),
                $processId.ToString(),
                [System.Text.Encoding]::ASCII
            )
        }
    }
    catch {}
}

function Release-ComObject {
    param([object]$Object)
    if ($null -ne $Object -and [System.Runtime.InteropServices.Marshal]::IsComObject($Object)) {
        [void][System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($Object)
    }
}

try {
    $resolvedInput = [System.IO.Path]::GetFullPath($InputPath)
    $resolvedOutput = [System.IO.Path]::GetFullPath($OutputPath)

    if (-not [System.IO.File]::Exists($resolvedInput)) {
        throw "Input file was not found: $resolvedInput"
    }

    $outputDirectory = [System.IO.Path]::GetDirectoryName($resolvedOutput)
    if (-not [System.IO.Directory]::Exists($outputDirectory)) {
        [void][System.IO.Directory]::CreateDirectory($outputDirectory)
    }

    switch ($Kind) {
        "powerpoint" {
            $app = New-Object -ComObject PowerPoint.Application
            Write-OfficeProcessId $app
            $document = $app.Presentations.Open($resolvedInput, $true, $false, $false)
            # 32 = ppSaveAsPDF
            $document.SaveAs($resolvedOutput, 32)
        }
        "word" {
            $app = New-Object -ComObject Word.Application
            Write-OfficeProcessId $app
            $app.Visible = $false
            $app.DisplayAlerts = 0
            $document = $app.Documents.Open($resolvedInput, $false, $true)
            # 17 = wdFormatPDF
            $document.ExportAsFixedFormat($resolvedOutput, 17)
        }
        "excel" {
            $app = New-Object -ComObject Excel.Application
            Write-OfficeProcessId $app
            $app.Visible = $false
            $app.DisplayAlerts = $false
            $document = $app.Workbooks.Open($resolvedInput, 0, $true)
            # 0 = xlTypePDF
            $document.ExportAsFixedFormat(0, $resolvedOutput)
        }
    }

    if (-not [System.IO.File]::Exists($resolvedOutput)) {
        throw "Microsoft Office did not create the PDF file."
    }
}
catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
finally {
    if ($null -ne $document) {
        try {
            if ($Kind -eq "powerpoint") {
                $document.Close()
            }
            elseif ($Kind -eq "word") {
                $document.Close($false)
            }
            else {
                $document.Close($false)
            }
        }
        catch {}
    }

    if ($null -ne $app) {
        try { $app.Quit() } catch {}
    }

    Release-ComObject $document
    Release-ComObject $app
    if (-not [string]::IsNullOrWhiteSpace($ProcessIdPath)) {
        try {
            [System.IO.File]::Delete([System.IO.Path]::GetFullPath($ProcessIdPath))
        }
        catch {}
    }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}
