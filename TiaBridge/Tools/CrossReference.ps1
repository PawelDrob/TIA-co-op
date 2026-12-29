# Tools\CrossReference.ps1 - cross_reference: where the exports in the project repo use a tag, an address, a member, a block or a
# data type (TiaChangeReports\crossref, the python of the repo's .venv). Reads files only; never touches TIA.
#
# Its python stays open between calls: reading a big project takes seconds, an answer after that some tens of milliseconds, as
# it reads again only what changed. It ends when the bridge does, as its stdin closes then, and by itself after a while with
# no question (--idle), as it holds the project in memory; the next call starts another.

# Past this an answer hangs: the process is ended, and the call throws.
$script:CrossReferenceLimitMinutes = 5
$script:CrossReferenceArguments = '-X utf8 -m TiaChangeReports.crossref --serve'
$script:CrossReferenceProcess = $null       # @{ process; errors = the task that reads its stderr } while one is open

function Start-CrossReference {
    $missing = Get-PythonProblem @('yaml')
    if ($missing) { throw "cross_reference needs python: $missing" }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $script:PythonExe
    $psi.Arguments = $script:CrossReferenceArguments
    $psi.WorkingDirectory = $script:PythonRoot
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    try { $p = [System.Diagnostics.Process]::Start($psi) }
    catch { throw "python could not be started: $($_.Exception.Message) $($script:PythonSetup)" }
    # stderr is read in the background, or a full pipe would hang the process
    $script:CrossReferenceProcess = @{ process = $p; errors = $p.StandardError.ReadToEndAsync() }
}

# Ends the process, if one is open, and returns the end of what it said on stderr.
function Stop-CrossReference {
    $open = $script:CrossReferenceProcess
    $script:CrossReferenceProcess = $null
    if (-not $open) { return '' }
    try {
        try { $open.process.StandardInput.Close() } catch { }
        if (-not $open.process.WaitForExit(2000)) { Stop-ProcessTree $open.process }
        try {
            if (-not $open.errors.Wait(2000)) { return '' }
            $said = $open.errors.Result.Trim()
            return $said.Substring([Math]::Max(0, $said.Length - 1000))
        }
        catch { return '' }
    }
    finally {
        try { $open.process.Dispose() } catch { }
    }
}

# The answer to a question (the arguments of Asked.answer, TiaChangeReports\crossref\__init__.py), as an object. A process that
# ended since the last question is started again, once.
function Invoke-CrossReference([System.Collections.IDictionary]$Question) {
    # the bytes themselves: StandardInput writes in the console's code page
    $line = (New-Object System.Text.UTF8Encoding $false).GetBytes((ConvertTo-Json $Question -Depth 4 -Compress) + "`n")
    $said = ''
    foreach ($attempt in 1, 2) {
        if ($script:CrossReferenceProcess -and $script:CrossReferenceProcess.process.HasExited) { $null = Stop-CrossReference }
        if (-not $script:CrossReferenceProcess) { Start-CrossReference }
        $p = $script:CrossReferenceProcess.process
        $answer = $null
        try {
            $p.StandardInput.BaseStream.Write($line, 0, $line.Length)
            $p.StandardInput.BaseStream.Flush()
            $answer = $p.StandardOutput.ReadLineAsync()
        }
        catch { $answer = $null }       # it ended just now
        if ($answer -and -not $answer.Wait([int]($script:CrossReferenceLimitMinutes * 60000))) {
            $null = Stop-CrossReference
            throw "cross_reference did not answer within $($script:CrossReferenceLimitMinutes) minutes, so the bridge ended its python. Ask for fewer names."
        }
        if ($answer -and $answer.Result) {
            try { return ($answer.Result | ConvertFrom-Json) }
            catch {
                $null = Stop-CrossReference
                throw "cross_reference returned invalid JSON: $($_.Exception.Message)"
            }
        }
        $said = Stop-CrossReference
    }
    throw "python $($script:CrossReferenceArguments) ended without an answer: $said"
}

# The folder a question is about -> @{ repo } or @{ refused = why }: the project repo of that name, else the connected
# project's, which in a background session with plain=true is its export folder.
function Get-CrossReferenceRepo([string]$Name) {
    $root = [string]$script:Bridge.settings.projectsRoot
    if ($Name) {
        $folder = Resolve-RepoFolder $root $Name
        if ($folder.refused) { return $folder }
        if (Test-Path -LiteralPath $folder.path -PathType Container) { return @{ repo = $folder.path } }
        $why = "No project repo '$Name' under $root."
    }
    elseif ($script:Bridge.repo) { return @{ repo = $script:Bridge.repo } }
    else { $why = 'No project is connected: call connect, or name the project repo in repo.' }
    $repos = @(Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue |
        Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'tiabridge.json') } | ForEach-Object { $_.Name })
    @{ refused = "$why Project repos there: $(if ($repos.Count) { $repos -join ', ' } else { 'none' })." }
}

function Invoke-CrossReferenceTool($a) {
    $where = Get-CrossReferenceRepo ([string]$a.repo)
    if ($where.refused) { return New-Refusal $where.refused }
    # what the answer leaves out goes in a file beside the call's log, a line for each place
    $dir = if ($script:Bridge.repo) { $script:Bridge.repo } else { Join-Path $script:Bridge.settings.projectsRoot '_bridge' }
    $all = "logs\$((Get-Date).ToString('yyyyMMdd_HHmmss_fff'))_cross_reference.txt"
    $null = New-Item -ItemType Directory -Force -Path (Join-Path $dir 'logs')
    $question = [ordered]@{ repo = $where.repo; names = @($a.names | Where-Object { $_ } | ForEach-Object { [string]$_ })
                            chars = [int]($script:Bridge.settings.maxResponseChars * 0.9); all_to = (Join-Path $dir $all) }
    foreach ($k in 'block', 'device', 'access') { if ($a.$k) { $question[$k] = [string]$a.$k } }
    if ($a.limit) { $question.limit = [int]$a.limit }

    $r = Invoke-CrossReference $question
    if ($r.refused) { return New-Refusal ([string]$r.refused) }
    if (-not $r.ok) { throw "python $($script:CrossReferenceArguments): $($r.error)" }
    $out = @{ ok = $true; items = @($r.items); exported = $r.exported }
    if ($r.notRead) { $out.notRead = @($r.notRead) }
    if ($r.all) { $out.all = $(if ($script:Bridge.repo) { $all } else { Join-Path $dir $all }) }
    $out
}

function Register-CrossReferenceTool {
    Register-McpTool -Name 'cross_reference' -Handler { param($a) Invoke-CrossReferenceTool $a } -Description (
        'Where the exports in the project repo use a name (no TIA access). Look here, not with a text search, before you rename, retype, move or delete a tag, a member or a block, ' +
        'or when you ask what writes one: a text search misses a use under another name, by a parameter, an instance or an address. ' +
        'It reads the files as they are now, your edits with them; what was changed in TIA since the last export (exported) is not there. ' +
        'writes: what gives it its value; passed: calls that hand it on in-out; reads; through: how it gets to a block that names it otherwise; usedIn: declarations and start values that name it; hmi: the HMI tags on it and where screens use them. ' +
        'A block: calledBy, instances, calls. A PLC data type or a member of one: everything of the type. line is the line of file. ' +
        'more says what a list leaves out; the file in all has every place. ' +
        'Before you call something unused, read named (it is named where the use cannot be read) and notRead (what no answer covers), and tell the user what is in no export: ' +
        'software units, HMI alarms, recipes, faceplates, alarm and trend views, and what a SCADA or another PLC accesses.') -Schema @{
        type = 'object'; required = @('names')
        properties = @{
            names = @{ type = 'array'; items = @{ type = 'string' }; description = 'as the code has it, the quotes may go: Motor_DB.Speed, Start_PB, %I0.0, FB_Motor, FB12, typeMotor.Speed, an HMI tag; #speed with block. * and ? list the names that fit' }
            block = @{ type = 'string'; description = 'the block of a #name; for any other name, only its uses in this block' }
            device = @{ type = 'string'; description = 'PLC, when the project has several; default each that has the name' }
            access = @{ type = 'string'; enum = @('read', 'write'); description = 'only what reads it, or only what gives it a value' }
            limit = @{ type = 'integer'; description = 'places per name; default 25' }
            repo = @{ type = 'string'; description = 'with no project connected: the project repo, its folder name under the projects root' } } }
}
