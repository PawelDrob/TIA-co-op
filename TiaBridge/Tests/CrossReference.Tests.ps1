$here = Split-Path -Parent $MyInvocation.MyCommand.Path
foreach ($f in 'Mcp.ps1', 'Tia.ps1', 'Repo.ps1', 'Rules.ps1', 'Bridge.ps1', 'Results.ps1', 'Tools\Objects.ps1', 'Tools\CrossReference.ps1') { . (Join-Path $here "..\$f") }

# cross_reference: what the exports of a project repo use, through the real TiaChangeReports\crossref (the python of the repo's
# .venv). No TIA: the tool reads files only. What an answer holds is tested there (TiaChangeReports\tests\test_crossref.py).

$script:Data = "{`n    S7_BlockNumber := `"10`"`n}`nDATA_BLOCK `"Recipe`"`n    VAR`n        Weight : Int;`n    END_VAR`n`nEND_DATA_BLOCK`n"
$script:Code = @'
{
    S7_BlockNumber := "11"
}
FUNCTION "Fill" : Void
    {
        S7_Language := "SCL"
    }
    NETWORK
        "Recipe".Weight := 5;
    END_NETWORK
END_FUNCTION
'@ -replace "`r`n", "`n"

# A project repo of a DB and a block that writes its member, as full_export leaves one.
function New-CrossReferenceRepo([string]$Root, [string]$Name) {
    $repo = Join-Path $Root $Name
    foreach ($d in 'plc', 'hmi', 'library') { Write-TextFile (Join-Path $repo "$d\.gitkeep") '' }
    Write-TextFile (Join-Path $repo 'tiabridge.json') '{}'
    Write-TextFile (Join-Path $repo 'plc\blocks\Recipe.s7dcl') $script:Data
    Write-TextFile (Join-Path $repo 'plc\blocks\Fill.s7dcl') $script:Code
    $repo
}

# A bridge with projects root Root, connected to the project of a repo there or (Name '') to none.
function Initialize-CrossReferenceBridge([string]$Root, [string]$Name = '', [int]$Chars = 20000) {
    Initialize-BridgeContext @{ projectsRoot = $Root; maxResponseChars = $Chars }
    if ($Name) { Set-BridgeProject -Name $Name -Path "C:\$Name.ap20" -Repo (Join-Path $Root $Name) }
}

function Get-CrossReference([string[]]$Names, [hashtable]$More = @{}) {
    $a = @{ names = $Names } + $More
    Invoke-CrossReferenceTool ([pscustomobject]$a)
}

Describe 'cross_reference' {
    $root = Join-Path $TestDrive 'projects'
    $repo = New-CrossReferenceRepo $root 'Line'

    It 'answers for the repo of the connected project' {
        Initialize-CrossReferenceBridge $root 'Line'
        $r = Get-CrossReference 'Recipe.Weight'
        $r.ok | Should Be $true
        @($r.items).Count | Should Be 1
        $r.items[0].name | Should BeExactly '"Recipe".Weight'
        @($r.items[0].writes).Count | Should Be 1
        $r.items[0].writes[0].block | Should Be 'Fill [FC11]'
        $r.items[0].writes[0].file | Should Be 'plc/blocks/Fill.s7dcl'
        $r.items[0].writes[0].at[0] | Should Be 'network 1, line 9: "Recipe".Weight := 5;'
        @($r.items[0].reads).Count | Should Be 0
        $r.ContainsKey('all') | Should Be $false
        $r.exported | Should Match '^no full_export recorded here'
        @($r.notRead).Count | Should Be 1
        $r.notRead[0] | Should Match '^HMI: no tag table in the exports'
    }

    It 'keeps its python open, and answers as the files are at each call' {
        Initialize-CrossReferenceBridge $root 'Line'
        $null = Get-CrossReference 'Recipe.Weight'
        $id = $script:CrossReferenceProcess.process.Id
        Write-TextFile (Join-Path $repo 'plc\blocks\Empty.s7dcl') ($script:Code -replace '"Fill"', '"Empty"' -replace '"11"', '"12"' -replace ':= 5', ':= 0')
        try { @((Get-CrossReference 'Recipe.Weight').items[0].writes).Count | Should Be 2 }
        finally { Remove-Item (Join-Path $repo 'plc\blocks\Empty.s7dcl') }
        $script:CrossReferenceProcess.process.Id | Should Be $id
    }

    It 'starts another when it ended, as it does after a while with no question' {
        Initialize-CrossReferenceBridge $root 'Line'
        $null = Get-CrossReference 'Recipe.Weight'
        $first = $script:CrossReferenceProcess.process
        $first.Kill()
        $null = $first.WaitForExit(5000)
        (Get-CrossReference 'Recipe.Weight').items[0].name | Should BeExactly '"Recipe".Weight'
        $script:CrossReferenceProcess.process.Id | Should Not Be $first.Id
    }

    It 'passes on the block, the access and the limit' {
        Initialize-CrossReferenceBridge $root 'Line'
        $r = Get-CrossReference 'Recipe', '#x' @{ block = 'Fill'; access = 'write'; limit = 1 }
        $r.items[0].PSObject.Properties.Name -contains 'reads' | Should Be $false
        $r.items[1].found | Should Be $false
        $r.items[1].why | Should Match 'not declared in Fill \[FC11\]'
    }

    It 'takes names with letters outside ASCII there and back' {
        $name = "Gr$([char]0xF6)$([char]0xDF)e"
        $file = Join-Path $repo "plc\blocks\$name.s7dcl"
        Write-TextFile $file ($script:Data -replace 'Recipe', $name -replace '"10"', '"13"')
        try {
            Initialize-CrossReferenceBridge $root 'Line'
            (Get-CrossReference "$name.Weight").items[0].name | Should BeExactly "`"$name`".Weight"
        }
        finally { Remove-Item -LiteralPath $file }
    }

    It 'writes every place to a file in logs when the answer leaves some out, and stays under the longest response' {
        foreach ($k in 1..60) { Write-TextFile (Join-Path $repo "plc\blocks\many\Fill$k.s7dcl") ($script:Code -replace '"Fill"', "`"Fill$k`"" -replace '"11"', "`"$(100 + $k)`"") }
        try {
            Initialize-CrossReferenceBridge $root 'Line' 4000
            $r = Get-CrossReference 'Recipe.Weight' @{ limit = 60 }
            $r.items[0].more.writes | Should Match '^\d+ more in \d+ blocks$'
            $r.all | Should Match '^logs\\\d{8}_\d{6}_\d{3}_cross_reference\.txt$'
            @(Get-Content -LiteralPath (Join-Path $repo $r.all) | Where-Object { $_ -match '^  write ' }).Count | Should Be 61
            (ConvertTo-Json $r -Depth 64 -Compress).Length | Should BeLessThan 4000
        }
        finally { Remove-Item (Join-Path $repo 'plc\blocks\many') -Recurse }
    }

    It 'refuses what cannot be answered, with why' {
        Initialize-CrossReferenceBridge $root 'Line'
        (Get-CrossReference @()).refused | Should Match 'names is empty'
        (Get-CrossReference 'Recipe' @{ access = 'all' }).refused | Should Match 'access is read or write'
        $null = New-Item -ItemType Directory -Path (Join-Path $root 'Bare')
        Initialize-CrossReferenceBridge $root 'Bare'
        (Get-CrossReference 'Recipe').refused | Should Match 'export the project first'
    }

    It 'reports a python that cannot be started' {
        $exe = $script:PythonExe; $ready = $script:PythonReady
        $null = Stop-CrossReference
        $script:PythonExe = Join-Path $TestDrive 'nosuch\python.exe'; $script:PythonReady = @{}
        try { Initialize-CrossReferenceBridge $root 'Line'; { Get-CrossReference 'Recipe' } | Should Throw 'cross_reference needs python' }
        finally { $script:PythonExe = $exe; $script:PythonReady = $ready }
    }

    It 'says what python said when it ends without an answer' {
        $arguments = $script:CrossReferenceArguments
        $null = Stop-CrossReference
        $script:CrossReferenceArguments = '-c "import sys; sys.exit(''no such thing'')"'
        try { Initialize-CrossReferenceBridge $root 'Line'; { Get-CrossReference 'Recipe' } | Should Throw 'ended without an answer: no such thing' }
        finally { $script:CrossReferenceArguments = $arguments; $null = Stop-CrossReference }
    }

    It 'ends a python that does not answer' {
        $arguments = $script:CrossReferenceArguments; $limit = $script:CrossReferenceLimitMinutes
        $null = Stop-CrossReference
        $script:CrossReferenceArguments = '-c "import time; time.sleep(60)"'; $script:CrossReferenceLimitMinutes = 0.02
        try {
            Initialize-CrossReferenceBridge $root 'Line'
            { Get-CrossReference 'Recipe' } | Should Throw 'did not answer within 0.02 minutes'
            $script:CrossReferenceProcess | Should BeNullOrEmpty
        }
        finally { $script:CrossReferenceArguments = $arguments; $script:CrossReferenceLimitMinutes = $limit }
    }
}

Describe 'cross_reference with no project connected' {
    $root = Join-Path $TestDrive 'unconnected'
    $null = New-CrossReferenceRepo $root 'Line'
    $null = New-Item -ItemType Directory -Path (Join-Path $root 'NoProject')
    Initialize-CrossReferenceBridge $root

    It 'takes the project repo by its name' {
        $r = Get-CrossReference 'Recipe.Weight' @{ repo = 'Line' }
        $r.items[0].writes[0].block | Should Be 'Fill [FC11]'
    }

    It 'names the project repos there are when none is named, or one that is not there' {
        (Get-CrossReference 'Recipe').refused | Should Be 'No project is connected: call connect, or name the project repo in repo. Project repos there: Line.'
        (Get-CrossReference 'Recipe' @{ repo = 'Other' }).refused | Should Match "^No project repo 'Other' under .*Project repos there: Line\.$"
    }

    It 'takes no path' {
        (Get-CrossReference 'Recipe' @{ repo = '..\Line' }).refused | Should Match 'plain folder name under the projects root'
    }
}

$null = Stop-CrossReference
