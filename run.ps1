param(
    [string]$Report = 'basis',
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ReportArgs
)

if ($Report -notin @('basis', 'eod', 'norway')) {
    throw 'Choose basis, eod or norway. Weekly balance code has not been added yet.'
}
Push-Location $PSScriptRoot
try {
    & 'C:\Users\martell.brighten\Documents\repos\.envs\env1.0\python.exe' -B "$PSScriptRoot/report_outputs.py" $Report -m $Report @ReportArgs
    $reportExitCode = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $reportExitCode
