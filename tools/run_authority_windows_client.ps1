[CmdletBinding()]
param(
    [Parameter()] [string] $Game,
    [Parameter()] [string] $ConnectionFile,
    [string] $WorkRoot,
    [string] $Python = 'python',
    [string] $NetworkDll,
    [ValidateSet('27093066')] [string] $StockSteamBuild,
    [ValidatePattern('^[0-9a-fA-F]{64}$')] [string] $NetworkDllSha256,
    [ValidateRange(1, 3600)] [int] $TimeoutSeconds = 1800,
    [ValidateRange(1, 3600)] [int] $ObserveSeconds = 30,
    [switch] $BaseGameOnly,
    [switch] $FreshCompanyProfile,
    [string] $GraphicsConfig,
    [switch] $ChooseCompanyShip,
    [ValidateRange(1, 200000)] [int] $CompanyShipIndex,
    [switch] $CompanyMotion,
    [switch] $TrialMotionWake,
    [switch] $TrialNativeMotionWake,
    [switch] $TraceMotionTransport,
    [switch] $TrialIndependentShipReceipts,
    [switch] $TrialShieldPreview,
    [switch] $CompanyMapMarker,
    [switch] $CompanyCombat,
    [switch] $TrialPvpTargetComponent,
    [ValidateRange(1, 200000)] [int] $TrialPveTargetIndex,
    [switch] $CompanyPvpShieldBurst,
    [switch] $CompanyPurchases,
    [switch] $CompanyUndockTest,
    [switch] $CompanyTradeView,
    [switch] $CompanySales,
    [switch] $CompanyFleetOrders,
    [ValidateCount(2, 2)] [string[]] $ObserveRegisteredNpc,
    [switch] $TrialNpcHealth,
    [switch] $TrialRegisteredNpcMeasurement,
    [switch] $CompanyCockpitPlayback,
    [switch] $CompanyCockpitContinuousPlayback,
    [switch] $CompanyCockpitNativeVelocity,
    [switch] $CompanyFlightTrail,
    [switch] $TrialCockpitCrossing,
    [switch] $TrialMenuTravel,
    [switch] $TrialArrivalCompensation,
    [switch] $TrialCoalescedReturn,
    [switch] $CompanyRadarPlacement,
    [ValidateRange(1, 200000)] [int] $CompanyCockpitPlaybackIndex,
    [ValidateRange(1, 200000)] [int] $CompanyHullPlaybackIndex,
    [switch] $CombatCapture
)

$ErrorActionPreference = 'Stop'

function Format-NativePath([string] $Path) {
    # Windows PowerShell 5.1 can merge the next argument into a quoted
    # path ending in a backslash. Keep drive roots absolute.
    $root = [IO.Path]::GetPathRoot($Path)
    $trimmed = $Path.TrimEnd('\', '/')
    if ($trimmed.Length -lt $root.Length) {
        return $root
    }
    return $trimmed
}

$menuMode = -not $PSBoundParameters.ContainsKey('ConnectionFile')
if ($TrialMenuTravel -and (-not $menuMode -or -not $CompanyCockpitPlayback)) {
    throw '-TrialMenuTravel requires an in-game menu join with automatic Company cockpit playback.'
}
if ($TrialCoalescedReturn -and -not $TrialMenuTravel) {
    throw '-TrialCoalescedReturn requires -TrialMenuTravel.'
}
if ($TrialArrivalCompensation -and (-not $menuMode -or -not ($TrialMenuTravel -or $CompanyFlightTrail))) {
    throw '-TrialArrivalCompensation requires a menu join with -CompanyFlightTrail or -TrialMenuTravel.'
}
if ($PSBoundParameters.ContainsKey('StockSteamBuild') -and -not $menuMode) {
    throw '-StockSteamBuild requires an in-game menu join.'
}
if ($TrialPvpTargetComponent -and (-not $menuMode -or -not $CompanyCombat -or -not $CompanyCockpitPlayback -or
    $PSBoundParameters.ContainsKey('TrialPveTargetIndex'))) {
    throw '-TrialPvpTargetComponent requires a menu join with -CompanyCombat, -CompanyCockpitPlayback and no -TrialPveTargetIndex.'
}
if ($PSBoundParameters.ContainsKey('TrialPveTargetIndex') -and
    (-not $menuMode -or -not $CompanyCombat -or -not $CompanyCockpitPlayback)) {
    throw '-TrialPveTargetIndex requires an in-game menu join with -CompanyCombat and -CompanyCockpitPlayback.'
}
if ($TrialIndependentShipReceipts -and (-not $menuMode -or -not $CompanyCockpitPlayback)) {
    throw '-TrialIndependentShipReceipts requires an in-game menu join with -CompanyCockpitPlayback.'
}
if ($TraceMotionTransport -and -not $menuMode) {
    throw '-TraceMotionTransport requires an in-game menu join.'
}
if ($TrialShieldPreview -and (-not $menuMode -or -not $CompanyCombat -or -not $CompanyCockpitPlayback -or
    $PSBoundParameters.ContainsKey('TrialPveTargetIndex'))) {
    throw '-TrialShieldPreview requires an in-game menu join with automatic Company cockpit playback and PvP combat.'
}
if ($TrialNativeMotionWake -and -not $menuMode) {
    throw '-TrialNativeMotionWake requires an in-game menu join.'
}
if (-not $menuMode -and $TrialMotionWake -and -not $CompanyMotion) {
    throw '-TrialMotionWake requires -CompanyMotion.'
}
if ($menuMode -and $CompanyMapMarker -and -not $CompanyCockpitPlayback) {
    throw 'Menu -CompanyMapMarker requires -CompanyCockpitPlayback.'
}
if ($CompanyMapMarker -and ((-not $menuMode -and -not $CompanyMotion) -or $ObserveRegisteredNpc)) {
    throw '-CompanyMapMarker requires -CompanyMotion and a Company pilot view'
}
if ($CompanyPvpShieldBurst -and (-not $CompanyCombat -or -not $CompanyCockpitPlayback)) {
    throw '-CompanyPvpShieldBurst requires -CompanyCombat and -CompanyCockpitPlayback.'
}
if ($menuMode -and $CompanyCombat -and -not $CompanyCockpitPlayback) {
    throw 'Menu -CompanyCombat requires -CompanyCockpitPlayback.'
}
if (-not $menuMode -and $CompanyCombat -and -not $CompanyMotion) {
    throw '-CompanyCombat requires -CompanyMotion'
}
if ($CompanyFleetOrders -and -not $CompanyPurchases) {
    throw '-CompanyFleetOrders requires -CompanyPurchases'
}
if ($menuMode -and $CompanyPurchases -and -not $CompanyTradeView) {
    throw 'Menu -CompanyPurchases requires -CompanyTradeView.'
}
if ($CompanySales -and (-not $CompanyPurchases -or -not $CompanyTradeView)) {
    throw '-CompanySales requires -CompanyPurchases and -CompanyTradeView'
}
if ($CompanyTradeView -and -not $CompanyPurchases) {
    throw '-CompanyTradeView requires -CompanyPurchases'
}
if ($CompanyUndockTest -and -not $CompanyPurchases) {
    throw '-CompanyUndockTest requires -CompanyPurchases'
}
if ($ChooseCompanyShip -and $PSBoundParameters.ContainsKey('CompanyShipIndex')) {
    throw 'Choose either an interactive ship prompt or a fixed company ship index.'
}
if ($PSBoundParameters.ContainsKey('CompanyHullPlaybackIndex') -and -not $CompanyMotion) {
    throw 'CompanyHullPlaybackIndex requires CompanyMotion.'
}
$fullCockpitFlight = $CompanyCockpitPlayback -and $CompanyCockpitContinuousPlayback -and $CompanyCockpitNativeVelocity -and $CompanyFlightTrail
if ($TrialCockpitCrossing -and (-not $menuMode -or -not $fullCockpitFlight)) {
    throw '-TrialCockpitCrossing requires an in-game menu join with -CompanyCockpitPlayback, -CompanyCockpitContinuousPlayback, -CompanyCockpitNativeVelocity and -CompanyFlightTrail.'
}
if ($menuMode -and ($CompanyCockpitContinuousPlayback -or $CompanyCockpitNativeVelocity -or $CompanyFlightTrail) -and
    -not $fullCockpitFlight) {
    throw 'Menu cockpit flight requires CompanyCockpitPlayback, CompanyCockpitContinuousPlayback, CompanyCockpitNativeVelocity and CompanyFlightTrail.'
}
if (-not $menuMode -and $CompanyCockpitContinuousPlayback -and (-not $CompanyMotion -or -not $CompanyCockpitPlayback)) {
    throw 'CompanyCockpitContinuousPlayback requires CompanyMotion and CompanyCockpitPlayback.'
}
if (-not $menuMode -and $CompanyCockpitNativeVelocity -and (-not $CompanyMotion -or -not $CompanyCockpitPlayback -or -not $FreshCompanyProfile)) {
    throw 'CompanyCockpitNativeVelocity requires CompanyMotion, CompanyCockpitPlayback and FreshCompanyProfile.'
}
if ($CompanyFlightTrail -and -not $CompanyCockpitContinuousPlayback) {
    throw 'CompanyFlightTrail requires CompanyCockpitContinuousPlayback.'
}
if ($menuMode -and $CompanyRadarPlacement -and -not $CompanyCockpitPlayback) {
    throw 'Menu CompanyRadarPlacement requires CompanyCockpitPlayback.'
}
if (-not $menuMode -and $CompanyRadarPlacement -and (-not $CompanyMotion -or -not $CompanyCockpitPlayback -or -not $FreshCompanyProfile)) {
    throw 'CompanyRadarPlacement requires CompanyMotion, CompanyCockpitPlayback and FreshCompanyProfile.'
}
if ($CompanyCockpitPlayback) {
    if (-not $menuMode -and -not $CompanyMotion) {
        throw 'CompanyCockpitPlayback requires CompanyMotion.'
    }
    if ($PSBoundParameters.ContainsKey('CompanyHullPlaybackIndex') -or $PSBoundParameters.ContainsKey('CompanyCockpitPlaybackIndex')) {
        throw 'Choose only one cockpit playback mode.'
    }
}
if ($PSBoundParameters.ContainsKey('CompanyCockpitPlaybackIndex')) {
    if (-not $CompanyMotion) {
        throw 'CompanyCockpitPlaybackIndex requires CompanyMotion.'
    }
    if ($PSBoundParameters.ContainsKey('CompanyHullPlaybackIndex')) {
        throw 'Choose either CompanyCockpitPlaybackIndex or CompanyHullPlaybackIndex.'
    }
    if ($PSBoundParameters.ContainsKey('CompanyShipIndex') -and $CompanyCockpitPlaybackIndex -eq $CompanyShipIndex) {
        throw 'CompanyCockpitPlaybackIndex requires the other Company ship index.'
    }
}
if ($ObserveRegisteredNpc -and (-not $CompanyMotion -or $CompanyCockpitPlayback -or
        $PSBoundParameters.ContainsKey('CompanyHullPlaybackIndex') -or $PSBoundParameters.ContainsKey('CompanyCockpitPlaybackIndex'))) {
    throw 'ObserveRegisteredNpc requires CompanyMotion with ship playback disabled.'
}
if ($TrialNpcHealth -and ($menuMode -or -not $BaseGameOnly -or -not $ObserveRegisteredNpc)) {
    throw 'TrialNpcHealth requires the diagnostic client, BaseGameOnly and ObserveRegisteredNpc.'
}
if ($TrialRegisteredNpcMeasurement -and (-not $BaseGameOnly -or $CompanyShipIndex -ne 1073 -or
        -not $ObserveRegisteredNpc -or $ObserveRegisteredNpc[0] -ne '943' -or $ObserveRegisteredNpc[1] -cne 'MFQ-419')) {
    throw 'TrialRegisteredNpcMeasurement requires the vanilla HVC-420 pilot observing 943 MFQ-419.'
}
$companyPilot = $ChooseCompanyShip -or $CompanyMotion -or $CompanyPurchases -or $PSBoundParameters.ContainsKey('CompanyShipIndex')
if ($FreshCompanyProfile -and -not $companyPilot) {
    throw 'FreshCompanyProfile requires a Company ship selection or Company play option.'
}
if ($CombatCapture -and -not $companyPilot) {
    throw 'CombatCapture requires a Company ship selection or Company play option.'
}
$playUntilExit = $menuMode -or ($companyPilot -and -not $PSBoundParameters.ContainsKey('ObserveSeconds') -and -not $PSBoundParameters.ContainsKey('TimeoutSeconds'))
if ($PSBoundParameters.ContainsKey('GraphicsConfig') -and (-not $playUntilExit -or -not $GraphicsConfig)) {
    throw 'Pass a nonempty GraphicsConfig path for a Company play-until-exit join.'
}
if ($companyPilot -and -not $playUntilExit -and -not $PSBoundParameters.ContainsKey('ObserveSeconds')) {
    $ObserveSeconds = 900
}
if (-not $playUntilExit -and $ObserveSeconds -ge $TimeoutSeconds) {
    throw 'Allow time for the initial join before the observation window.'
}
$packageRoot = Split-Path -Parent $PSScriptRoot
$client = Join-Path $PSScriptRoot 'dev/authority_windows_fixture_client.py'
if (-not $PSBoundParameters.ContainsKey('Game')) {
    $discovery = @(& $Python $client '--find-game')
    if ($LASTEXITCODE -ne 0 -or $discovery.Count -ne 1) {
        throw 'Could not find X4 Foundations in Steam libraries. Pass -Game with its installed folder.'
    }
    $Game = ($discovery[0] | ConvertFrom-Json).game
    if ($Game -isnot [string] -or -not [IO.Path]::IsPathRooted($Game)) {
        throw 'Steam discovery did not return an absolute game folder. Pass -Game.'
    }
}
$gameDirectory = Get-Item -LiteralPath $Game
$connection = if ($menuMode) { $null } else { Get-Item -LiteralPath $ConnectionFile }
if (-not $gameDirectory.PSIsContainer -or ($connection -and $connection.PSIsContainer)) {
    throw 'Use an installed X4 game directory and, for invitation mode, a private connection.json file.'
}
# Resolve through the provider: on Windows PowerShell 5.1 DirectoryInfo.Parent has no PSIsContainer.
$workRootPath = if ($WorkRoot) { $WorkRoot } elseif ($gameDirectory.Parent) { $gameDirectory.Parent.FullName } else { $null }
if (-not $workRootPath -or -not (Test-Path -LiteralPath $workRootPath -PathType Container)) {
    throw 'WorkRoot must be an existing directory on the game drive.'
}
$parent = Get-Item -LiteralPath $workRootPath
if (-not $parent.PSIsContainer -or
    [IO.Path]::GetPathRoot($parent.FullName) -ne [IO.Path]::GetPathRoot($gameDirectory.FullName)) {
    throw 'WorkRoot must be an existing directory on the game drive.'
}

if ($NetworkDll -or $NetworkDllSha256) {
    if (-not $NetworkDll -or -not $NetworkDllSha256) {
        throw 'Pass both NetworkDll and its independently verified NetworkDllSha256.'
    }
} else {
    $build = Get-Content -LiteralPath (Join-Path $packageRoot 'BUILD.json') -Raw | ConvertFrom-Json
    if ($null -eq $build.network_dll) {
        throw 'Pass NetworkDll and its independently verified NetworkDllSha256.'
    }
    $NetworkDll = Join-Path $packageRoot 'network/x4lan_net_64.dll'
    $NetworkDllSha256 = $build.network_dll.sha256
}
$dll = Get-Item -LiteralPath $NetworkDll
if ($dll.PSIsContainer -or (Get-FileHash -LiteralPath $dll.FullName -Algorithm SHA256).Hash -ne $NetworkDllSha256) {
    throw 'Windows network DLL differs from its expected SHA-256.'
}

$runId = 'x4-authority-' + [guid]::NewGuid().ToString('N')
$parentPath = Format-NativePath $parent.FullName
$clientArgs = @(
    '--isolated-fixture-test',
    '--timeout', [string]$TimeoutSeconds,
    '--game', (Format-NativePath $gameDirectory.FullName),
    '--view-container', (Join-Path $parentPath "$runId-view"),
    '--out', (Join-Path $parentPath "$runId-run"),
    '--network-dll', (Format-NativePath $dll.FullName),
    '--network-dll-sha256', $NetworkDllSha256.ToLowerInvariant()
)
# Both entry points negotiate the same Company capabilities before downloading.
if ($CompanyPurchases) { $clientArgs += '--company-purchases' }
if ($CompanyTradeView) { $clientArgs += '--company-trade-view' }
if ($CompanySales) { $clientArgs += '--company-sales' }
if ($CompanyFleetOrders) { $clientArgs += '--company-fleet-orders' }
if ($CompanyUndockTest) { $clientArgs += '--company-undock-test' }
if ($GraphicsConfig) {
    $resolvedConfig = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($GraphicsConfig)
    $clientArgs += @('--graphics-config', (Format-NativePath $resolvedConfig))
}
if ($menuMode) {
    $clientArgs += @('--menu', '--base-game-only')
    if ($PSBoundParameters.ContainsKey('StockSteamBuild')) {
        $clientArgs += @('--stock-steam-build', $StockSteamBuild)
    }
    if ($CompanyMapMarker) { $clientArgs += '--company-map-marker' }
    if ($CompanyRadarPlacement) { $clientArgs += '--company-radar-placement' }
    if ($CompanyCockpitPlayback) { $clientArgs += '--company-cockpit-playback' }
    if ($CompanyFlightTrail) {
        $clientArgs += @('--company-cockpit-continuous-playback', '--company-cockpit-native-velocity', '--company-flight-trail')
    }
    if ($TrialCockpitCrossing) { $clientArgs += '--trial-cockpit-crossing' }
    if ($TrialMenuTravel) { $clientArgs += '--trial-menu-travel' }
    if ($TrialArrivalCompensation) { $clientArgs += '--trial-arrival-compensation' }
    if ($TrialCoalescedReturn) { $clientArgs += '--trial-coalesced-return' }
    if ($CompanyCombat) { $clientArgs += '--company-combat' }
    if ($TrialPvpTargetComponent) { $clientArgs += '--trial-pvp-target-component' }
    if ($PSBoundParameters.ContainsKey('TrialPveTargetIndex')) {
        $clientArgs += @('--trial-pve-target-index', [string]$TrialPveTargetIndex)
    }
    if ($TrialMotionWake) { $clientArgs += '--trial-motion-wake' }
    if ($TrialNativeMotionWake) { $clientArgs += '--trial-native-motion-wake' }
    if ($TraceMotionTransport) { $clientArgs += '--trace-motion-transport' }
    if ($TrialIndependentShipReceipts) { $clientArgs += '--trial-independent-ship-receipts' }
    if ($TrialShieldPreview) { $clientArgs += '--trial-shield-preview' }
    & $Python $client @clientArgs
    exit $LASTEXITCODE
}
$clientArgs += @('--connection-file', (Format-NativePath $connection.FullName))
if ($playUntilExit) {
    $clientArgs += '--play-until-exit'
} else {
    $clientArgs += @('--observe-seconds', [string]$ObserveSeconds)
}
if ($BaseGameOnly) {
    $clientArgs += '--base-game-only'
}
if ($FreshCompanyProfile) {
    $clientArgs += '--fresh-company-profile'
}
if ($PSBoundParameters.ContainsKey('CompanyShipIndex')) {
    $clientArgs += @('--company-ship-index', [string]$CompanyShipIndex)
}
if ($CompanyMotion) {
    $clientArgs += '--company-motion'
    if ($CompanyMapMarker) { $clientArgs += '--company-map-marker' }
    if ($CompanyCombat) { $clientArgs += '--company-combat' }
    if ($CompanyPvpShieldBurst) { $clientArgs += '--company-pvp-shield-burst' }
    if ($PSBoundParameters.ContainsKey('CompanyHullPlaybackIndex')) {
        $clientArgs += @('--company-hull-playback-index', [string]$CompanyHullPlaybackIndex)
    } elseif ($PSBoundParameters.ContainsKey('CompanyCockpitPlaybackIndex')) {
        $clientArgs += @('--company-cockpit-playback-index', [string]$CompanyCockpitPlaybackIndex)
    } elseif ($ObserveRegisteredNpc) {
        $clientArgs += @('--observe-registered-npc', $ObserveRegisteredNpc[0], $ObserveRegisteredNpc[1])
        if ($TrialNpcHealth) { $clientArgs += '--trial-npc-health' }
        if ($TrialRegisteredNpcMeasurement) { $clientArgs += '--trial-registered-npc-measurement' }
    } elseif ($CompanyCockpitPlayback) {
        $clientArgs += '--company-cockpit-playback'
        if ($CompanyCockpitContinuousPlayback) { $clientArgs += '--company-cockpit-continuous-playback' }
        if ($CompanyCockpitNativeVelocity) { $clientArgs += '--company-cockpit-native-velocity' }
        if ($CompanyFlightTrail) { $clientArgs += '--company-flight-trail' }
        if ($CompanyRadarPlacement) { $clientArgs += '--company-radar-placement' }
    }
} elseif ($ChooseCompanyShip) {
    $clientArgs += '--choose-company-ship'
}
if ($TrialMotionWake) { $clientArgs += '--trial-motion-wake' }
if ($CombatCapture) {
    $clientArgs += '--combat-capture'
}
& $Python $client @clientArgs
exit $LASTEXITCODE
