"""Render the explicitly installed local Company radar-contact action."""
from pathlib import Path
import re
from xml.etree import ElementTree

_DEV = Path(__file__).resolve().parents[2] / 'tools/dev'
_RESOLVER = _DEV / 'authority_company_radar_contact_resolver.xml'
_ACTION = _DEV / 'authority_company_radar_contact_action.xml'
_LEASE_TOKEN = '__RADAR_CONTACT_ACTION_LEASE__'
_SCHEMA = 'http://www.w3.org/2001/XMLSchema-instance'
_SHARED_LIBRARIES = ('CheckContact', 'AppendContact')


def radar_contact_action_template():
    """Return inert scene MD. Its lease token cannot match a legitimate owner."""
    template = _ACTION.read_text(encoding='utf-8')
    if template.count(_LEASE_TOKEN) != 1:
        raise ValueError('radar contact action no longer has exactly one lease placeholder')
    action = ElementTree.fromstring(template)
    libraries = ElementTree.parse(_RESOLVER).getroot().find('cues')
    for name in _SHARED_LIBRARIES:
        matches = libraries.findall(f"library[@name='{name}'][@purpose='include_actions']")
        if len(matches) != 1:
            raise ValueError('radar contact resolver library missing or ambiguous')
        action.find('cues').append(matches[0])
    ElementTree.register_namespace('xsi', _SCHEMA)
    ElementTree.indent(action, space=' ')
    return ElementTree.tostring(action, encoding='utf-8', xml_declaration=True)


def render_radar_contact_action(lease):
    """Return the action MD armed for exactly one configured local scene owner."""
    if type(lease) is not str or re.fullmatch(r'[0-9a-f]{32}', lease) is None:
        raise ValueError('radar contact scene lease must be 32 lowercase hex characters')
    return radar_contact_action_template().replace(_LEASE_TOKEN.encode('ascii'), lease.encode('ascii'), 1)
