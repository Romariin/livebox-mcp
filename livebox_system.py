"""Diagnostics du système, de la sauvegarde opérateur et des services Orange."""
from datetime import datetime
import re
from typing import Any


def _matched(value, pattern):
    return value if isinstance(value, str) and re.fullmatch(pattern, value, re.ASCII) else None


def _model(info):
    pattern = r'Livebox(?: ?(?:W?\d|Pro(?: ?\d)?|Play|Fibre))?'
    return _matched(info.get('ProductClass'), pattern) or _matched(info.get('ModelName'), pattern)


def _uptime(value):
    if _matched(value, r"\d{1,10}"):
        value = int(value)
    return value if type(value) is int and 0 <= value <= 2**32 - 1 else None


def _backup_date(value):
    # Certains firmwares ajoutent Z à une heure locale : conserver l'heure annoncée.
    if not _matched(value, r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)?"):
        return None
    try:
        datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    return value


def _voice_status(box):
    # VoiceApi.line_status() confond une réponse absente avec une ligne désactivée.
    trunks = box.call('VoiceService.VoiceApplication', 'listTrunks')
    if not isinstance(trunks, list):
        return None
    for trunk in trunks:
        lines = trunk.get('trunk_lines')
        if not isinstance(lines, list):
            return None
        for line in lines:
            if line.get('enable') == 'Enabled':
                return _matched(line.get('status'), r'Up|Down|Disabled|Initializing|Registering|Error')
            if line.get('enable') != 'Disabled':
                return None
    return 'Disabled'


def _diagnostic(label, unavailable, **fields):
    if all(value is None for value in fields.values()):
        raise ValueError(f'Aucune information disponible : {label}.')
    fields['unavailable'] = unavailable
    return fields


def register(server, connection, read_only, partial, flag):
    @server.tool(annotations=read_only)
    def livebox_system() -> dict[str, Any]:
        """Lire le modèle, le firmware et la durée de fonctionnement en secondes, sans numéro de série."""
        unavailable = {}
        with connection() as box:
            info = partial(unavailable, 'system', box.system.device_info)
        if not isinstance(info, dict):
            info = {}
        model = partial(unavailable, 'model', lambda: _model(info))
        firmware = partial(unavailable, 'firmware', lambda: _matched(
            info.get('SoftwareVersion'), r'(?:SG[A-Z0-9]{2}|GFAA|FAST\d{4})-[a-z]{2}-[A-Z]\d{1,3}(?:\.[A-Z]\d{1,3}){1,4}(?:_\d{1,3})?'))
        uptime = partial(unavailable, 'uptime_s', lambda: _uptime(info.get('UpTime')))
        return _diagnostic('système', unavailable, model=model, firmware=firmware, uptime_s=uptime)

    @server.tool(annotations=read_only)
    def livebox_backup() -> dict[str, Any]:
        """Lire l’état de la sauvegarde opérateur et la date annoncée, sans lancer de sauvegarde ni de restauration."""
        unavailable = {}
        with connection() as box:
            data = partial(unavailable, 'backup', box.system.backup_status)
        if not isinstance(data, dict):
            data = {}
        enabled = partial(unavailable, 'enabled', lambda: flag(data.get('Enable', data.get('Enabled'))))
        last_backup = partial(unavailable, 'last_backup', lambda: _backup_date(data.get('ConfigDate')))
        status = partial(unavailable, 'status', lambda: _matched(
            data.get('Status'), r'Enabled|Disabled|Idle|InProgress|Success|Failed|Error'))
        return _diagnostic('sauvegarde', unavailable, enabled=enabled, status=status, last_backup=last_backup)

    @server.tool(annotations=read_only)
    def livebox_services() -> dict[str, Any]:
        """Lire l’état IPTV et téléphonique, sans consulter le journal ni divulguer de numéro."""
        unavailable = {}
        with connection() as box:
            iptv = partial(unavailable, 'iptv', lambda: _matched(
                box.network.iptv_status(), r'Available|Unavailable|NotAvailable|Enabled|Disabled|Up|Down|Error'))
            voip = partial(unavailable, 'voip', lambda: _voice_status(box))
        return _diagnostic('services', unavailable, iptv=iptv, voip=voip)
