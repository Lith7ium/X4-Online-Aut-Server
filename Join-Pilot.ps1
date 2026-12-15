[CmdletBinding()]
param(
    [Parameter()] [string] $ConnectionFile,
    [string] $Game,
    [string] $WorkRoot,
    [string] $Python,
    [string] $GraphicsConfig,
    [string] $NetworkDll,
    [ValidateSet('27093066')] [string] $StockSteamBuild,
    [switch] $MenuCombat,
    [switch] $TrialPvpTargetComponent,
    [switch] $TrialMenuCompany,
    [ValidateRange(1, 200000)] [int] $TrialPveTargetIndex,
    [switch] $MenuMapMarker,
    [switch] $CompanyRadarPlacement,
    [switch] $MenuCockpitFlight,
    [switch] $TrialMenuTravel,
    [switch] $TrialArrivalCompensation,
    [switch] $TrialCoalescedReturn,
    [switch] $TrialMotionWake,
    [switch] $TrialNativeMotionWake,
    [switch] $TraceMotionTransport,
    [switch] $TrialIndependentShipReceipts,
    [switch] $TrialShieldPreview,
    [ValidatePattern('^[0-9a-fA-F]{64}$')] [string] $NetworkDllSha256
)

$ErrorActionPreference = 'Stop'
$launcher = Join-Path $PSScriptRoot 'tools/run_authority_windows_client.ps1'
if ($PSBoundParameters.ContainsKey('StockSteamBuild') -and $PSBoundParameters.ContainsKey('ConnectionFile')) {
    throw '-StockSteamBuild requires an in-game menu join.'
}
if ($TrialNativeMotionWake -and $PSBoundParameters.ContainsKey('ConnectionFile')) {
    throw '-TrialNativeMotionWake requires an in-game menu join.'
}
if ($TrialPvpTargetComponent -and ($PSBoundParameters.ContainsKey('ConnectionFile') -or -not $MenuCombat -or
    $PSBoundParameters.ContainsKey('TrialPveTargetIndex'))) {
    throw '-TrialPvpTargetComponent requires an in-game menu join with -MenuCombat and no -TrialPveTargetIndex.'
}
if (($MenuCombat -or $TrialMenuCompany -or $MenuMapMarker -or $MenuCockpitFlight -or $CompanyRadarPlacement -or
     $TrialIndependentShipReceipts -or $TrialMenuTravel -or $TrialArrivalCompensation -or $TrialCoalescedReturn) -and
    $PSBoundParameters.ContainsKey('ConnectionFile')) {
    throw 'Menu options require an in-game menu join.'
}
if ($TrialArrivalCompensation -and -not ($MenuCockpitFlight -or $TrialMenuTravel)) {
    throw '-TrialArrivalCompensation requires -MenuCockpitFlight or -TrialMenuTravel.'
}
if ($PSBoundParameters.ContainsKey('TrialPveTargetIndex') -and
    ($PSBoundParameters.ContainsKey('ConnectionFile') -or -not $MenuCombat)) {
    throw '-TrialPveTargetIndex requires an in-game menu join with -MenuCombat.'
}
if ($TrialShieldPreview -and ($PSBoundParameters.ContainsKey('ConnectionFile') -or -not $MenuCombat -or
    $PSBoundParameters.ContainsKey('TrialPveTargetIndex'))) {
    throw '-TrialShieldPreview requires an in-game menu join with -MenuCombat for PvP.'
}
$null = $PSBoundParameters.Remove('MenuCombat')
$null = $PSBoundParameters.Remove('TrialMenuCompany')
$null = $PSBoundParameters.Remove('MenuMapMarker')
$null = $PSBoundParameters.Remove('MenuCockpitFlight')
if ($PSBoundParameters.ContainsKey('ConnectionFile')) {
    & $launcher @PSBoundParameters -BaseGameOnly -FreshCompanyProfile -CompanyMotion -CompanyCockpitPlayback
} else {
    if ($TrialMenuCompany) {
        $PSBoundParameters['CompanyPurchases'] = $true
        $PSBoundParameters['CompanyTradeView'] = $true
        $PSBoundParameters['CompanySales'] = $true
        $PSBoundParameters['CompanyFleetOrders'] = $true
        $PSBoundParameters['CompanyUndockTest'] = $true
    }
    & $launcher @PSBoundParameters -CompanyCockpitPlayback -CompanyCombat:$MenuCombat -CompanyMapMarker:$MenuMapMarker `
        -CompanyCockpitContinuousPlayback:$MenuCockpitFlight -CompanyCockpitNativeVelocity:$MenuCockpitFlight -CompanyFlightTrail:$MenuCockpitFlight
}
exit $LASTEXITCODE
