"""Diagnostics réseau passifs, sans identité des appareils ni adresse WAN."""
import ipaddress
import re
from typing import Any


def _counter(value):
    if isinstance(value, str) and re.fullmatch(r'[0-9]{1,20}', value):
        value = int(value)
    return value if type(value) is int and 0 <= value < 2**64 else None


def _traffic(box):
    # wan_counters() de liveboxapi 0.1.1 remplace les octets absents par zéro.
    stats = box.call(f'NeMo.Intf.{box.network._wan_interface}', 'getNetDevStats')
    counters = {'multicast': _counter(stats.get('Multicast')), 'collisions': _counter(stats.get('Collisions'))}
    for direction in ('Rx', 'Tx'):
        for field in ('Bytes', 'Packets', 'Errors', 'Discards', 'Dropped'):
            counters[f'{direction.lower()}_{field.lower()}'] = _counter(stats.get(direction + field))
    return counters if any(value is not None for value in counters.values()) else None


def _present(value, parser):
    if not isinstance(value, str):
        return None
    if not value:
        return False
    try:
        return not parser(value).is_unspecified
    except ValueError:
        return None


def _interface(value):
    if not isinstance(value, str) or not value:
        return 'unknown'
    name = value.lower()
    if name.startswith(('eth', 'laneth')):
        return 'ethernet'
    if name.startswith(('wifi', 'wi-fi', 'wlan', 'vap', 'wl0', 'wl1', 'wl2')):
        return 'wifi'
    return 'other'


def _summary(box, flag):
    # devices() ne distingue pas un champ Active manquant d'un appareil inactif.
    devices = box.call('Devices', 'get', {'expression': 'physical'})
    if not isinstance(devices, list):
        return None
    counts = {'active': 0, 'inactive': 0, 'unknown': 0}
    interfaces = {}
    local = 0
    for device in devices:
        mac = device.get('PhysAddress')
        if not isinstance(mac, str) or not re.fullmatch(r'[0-9a-fA-F]{2}([:-][0-9a-fA-F]{2}){5}', mac):
            continue
        active = flag(device.get('Active'))
        counts['unknown' if active is None else 'active' if active else 'inactive'] += 1
        interface = _interface(device.get('InterfaceName') or device.get('Layer2Interface'))
        interfaces[interface] = interfaces.get(interface, 0) + 1
        if int(mac[:2], 16) & 2:
            local += 1
    total = sum(counts.values())
    if devices and not total:
        return None
    return {'total': total, **counts, 'interfaces': interfaces, 'locally_administered_macs': local}


def register(server, connection, read_only, partial, flag):
    @server.tool(annotations=read_only)
    def livebox_traffic() -> dict[str, Any]:
        """Lire les compteurs cumulés du WAN (rx : réception, tx : émission), sans test de débit.

        Les compteurs absents valent null. Ils peuvent repartir à zéro ou déborder.
        """
        with connection() as box:
            counters = partial({}, 'wan', lambda: _traffic(box))
        if counters is None:
            raise ValueError('Aucun compteur de trafic WAN disponible.')
        return counters

    @server.tool(annotations=read_only)
    def livebox_ipv6() -> dict[str, Any]:
        """Lire l’état IPv6 déclaré, la présence d’une adresse et la délégation de préfixe.

        Sans adresse ni préfixe en sortie. Le lien WAN général ne garantit pas la connectivité IPv6.
        Aucun test de connexion n’est effectué.
        """
        unavailable = {}

        def configuration():
            data = box.network.ipv6()
            status = data.get('Status')
            connected = flag(data.get('Connected'))
            if connected is None and isinstance(status, str):
                connected = {'connected': True, 'disconnected': False, 'up': True, 'down': False}.get(status.lower())
            result = {'enabled': flag(data.get('Enable')), 'connected': connected,
                      'has_address': _present(data.get('IPv6Address'), ipaddress.IPv6Interface),
                      'ipv4_user_requested': flag(data.get('IPv4UserRequested')),
                      'prefix_delegation_enabled': flag(data.get('PrefixDelegationEnable'))}
            return result if any(value is not None for value in result.values()) else None

        def wan_status():
            data = box.call('NMC', 'getWANStatus')
            link, wan = flag(data.get('LinkState')), flag(data.get('WanState'))
            result = {'wan_up': False if False in (link, wan) else True if link and wan else None,
                      'has_address': _present(data.get('IPv6Address'), ipaddress.IPv6Interface),
                      'has_delegated_prefix': _present(data.get('IPv6DelegatedPrefix'), ipaddress.IPv6Network)}
            return result if any(value is not None for value in result.values()) else None

        with connection() as box:
            config = partial(unavailable, 'ipv6', configuration)
            wan = partial(unavailable, 'wan', wan_status)
        if config is None and (wan is None or wan['has_address'] is None and wan['has_delegated_prefix'] is None):
            raise ValueError('Aucune information IPv6 disponible.')
        return {'ipv6': config, 'wan': wan, 'unavailable': unavailable}

    @server.tool(annotations=read_only)
    def livebox_device_summary() -> dict[str, Any]:
        """Compter les appareils connus par activité et par interface, sans nom ni adresse.

        Les interfaces et MAC administrées localement sont comptées sur l’ensemble des appareils.
        Une MAC locale n’est pas nécessairement aléatoire.
        """
        with connection() as box:
            summary = partial({}, 'devices', lambda: _summary(box, flag))
        if summary is None:
            raise ValueError('Aucun inventaire des appareils disponible.')
        return summary
