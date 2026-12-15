"""Selected-seat movement for the private same-process menu pilot."""
from copy import copy

from .company_cockpit_health import CompanyCockpitHealthBridge
from .company_motion_reconnect import ReconnectingCompanyMotionClient
from .company_motion_source import CompanyMotionSource
from .company_motion_timing import MotionTransportTrace
from .experimental_tls_tunnel import check_motion_service
from .trusted_load_messages import validate_ship_motion_credential


async def menu_motion_available(*, server_host, server_port, server_fingerprint, shared_key):
    """Probe the existing authenticated motion service without making a claim."""
    phase = await check_motion_service(server_host=server_host, server_port=server_port,
                                       server_fingerprint=server_fingerprint, shared_key=shared_key)
    return phase == 'ready'


def validate_menu_health_bridge(owner, credential, health_bridge):
    """Keep local health synchronization scoped to the admitted combat grant."""
    if (not isinstance(health_bridge, CompanyCockpitHealthBridge)
            or (health_bridge.generation, health_bridge.epoch, health_bridge.index) !=
            (credential['generation'], credential['epoch'], credential['index'])
            or getattr(owner, 'motion_port', None) is None
            or getattr(owner, 'combat_port', None) is None):
        raise ValueError('cockpit health requires the admitted motion and combat grant')


def menu_timing_options(requested, resources, result):
    """Keep timing local to this admission and export it after polling ends."""
    if not requested:
        return {}
    trace = MotionTransportTrace()
    resources.callback(lambda: result.update(motion_transport_trace=trace.report()))
    return {'transport_trace': trace}


def menu_travel_options(args, *, menu_observer):
    """Keep the internal round-trip configuration identical on both pilots."""
    if menu_observer is not True or not args.base_game_only or not args.company_cockpit_playback:
        raise ValueError('--trial-menu-travel requires a base-game menu join with automatic cockpit playback')
    options = copy(args)
    options.company_cockpit_continuous_playback = True
    options.company_cockpit_native_velocity = True
    options.company_flight_trail = True
    options.company_radar_placement = True
    options.trial_motion_wake = True
    options.trial_native_motion_wake = True
    return options


def validate_arrival_compensation(args, *, menu_observer):
    """Only enable bounded timing correction with a complete menu flight source."""
    requested = getattr(args, 'trial_arrival_compensation', False)
    if type(requested) is not bool or (requested and not (
            menu_observer is True and args.company_cockpit_playback is True
            and args.company_cockpit_continuous_playback is True
            and args.company_cockpit_native_velocity is True and args.company_flight_trail is True)):
        raise ValueError('--trial-arrival-compensation requires a menu observer with continuous cockpit '
                         'playback, native velocity and flight trail')


def validate_route_reset_trial(requested, *, cockpit_observer):
    if type(requested) is not bool or (requested and cockpit_observer is not True):
        raise ValueError('route reset requires a cockpit motion observer')


def attach_menu_motion(owner, source, *, world_epoch, ship_index, validate_peer, health_bridge=None,
                       snapshot_credit_trial=False, route_reset_trial=False, transport_trace=None,
                       coalesced_return_trial=False):
    """Bind movement to this admission and its local verified seat."""
    if type(source) is not CompanyMotionSource or not callable(validate_peer):
        raise ValueError('verified local movement source and process peer guard required')
    if source.registry is None or source.registry[1] != ship_index:
        raise ValueError('local movement source differs from the admitted seat')
    if type(snapshot_credit_trial) is not bool or (snapshot_credit_trial and not source.cockpit_radar_playback):
        raise ValueError('independent ship receipts require a cockpit motion observer')
    validate_route_reset_trial(route_reset_trial, cockpit_observer=source.cockpit_radar_playback)
    if type(coalesced_return_trial) is not bool or (coalesced_return_trial and not route_reset_trial):
        raise ValueError('menu sector returns require cockpit route reset')
    credential = validate_ship_motion_credential(
        owner.ship_motion_credential, index=ship_index,
        session_epoch=world_epoch, registry_epoch=source.registry[0])
    connect = (ReconnectingCompanyMotionClient.observing
               if source.cockpit_radar_playback else ReconnectingCompanyMotionClient)
    options = {'snapshot_credit_trial': True} if snapshot_credit_trial else {}
    if route_reset_trial:
        options['route_reset_trial'] = True
    if coalesced_return_trial:
        options['coalesced_return_trial'] = True
    if transport_trace is not None:
        options['transport_trace'] = transport_trace
    if health_bridge is not None:
        if not source.cockpit_radar_playback:
            raise ValueError('cockpit health requires a cockpit motion observer')
        validate_menu_health_bridge(owner, credential, health_bridge)
        options['on_clock'] = health_bridge.on_clock
    return connect(owner.motion_port, credential, source, validate_peer, **options)


def poll_menu_flight(session, motion, *, wake_on_motion, wake_on_native_motion=False):
    """Keep control commands responsive while servicing the current motion link."""
    readers = ()
    if motion is not None:
        health_reader = motion.native_health_wake_reader
        preview_reader = getattr(motion, 'preview_wake_reader', None)
        remote_reader = motion.wake_reader if wake_on_motion else None
        readers = tuple(reader for reader in (health_reader, preview_reader, remote_reader) if reader is not None)
        if wake_on_native_motion:
            native_reader = motion.native_motion_wake_reader
            if native_reader is not None and native_reader not in readers:
                readers += (native_reader,)
    if readers:
        session.poll(.1, wake_reader=readers[0] if len(readers) == 1 else readers)
    else:
        session.poll(.1)
    if motion is not None:
        motion.poll()
