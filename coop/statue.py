"""Statue menu, per-character upgrade and checkpoint-rest co-ordination.

The original statue menu is driven by OI18 alterable values (0 restore/enhance,
1 save/menu, 5 level-up) plus the native checkpoint countdown. This module
models those options for both players, validates and commits one upgrade per
command, and routes a rest through the map coordinator so a shared population
refresh stays deferred while the other player is still active.

No native action is executed here; the adapter turns the returned plans into
the original menu writes on the game thread.
"""

from copy import deepcopy
import math
from threading import RLock

from .maps import identifier

SCHEMA = 'bloodroot.statue.v1'
PLAYERS = ('p1', 'p2')
ATTRIBUTES = ('vitality', 'spirit', 'technique', 'endurance', 'blood', 'root')
MAX_ATTRIBUTE = 99
# Level = (sum of the six attributes) - 5; with each attribute capped at 99 the
# original level cap is 6*99-5 = 589, not 99 (graduation saves exceed 99).
MAX_LEVEL = 589
MENU_OPTIONS = {
    'restore': {'page': 'restore_or_enhance', 'cursor': 0,
                'native': ['OI18.AV0=0', 'hide strengthen text', 'show 強化文字', 'force HP/MP icon animation']},
    'save': {'page': 'save_or_menu', 'cursor': 1,
             'native': ['OI18.AV0=1', 'set operation-control flag', 'start fast loop メニュー用', 'show save text']},
    'level_up': {'page': 'level_up', 'cursor': 5,
                 'native': ['OI18.AV0=5', 'set 必要経験値合算 counter', 'set レベル数値 counter']},
    'rest': {'page': 'rest', 'cursor': None,
             'native': ['OI18.AV0=1', 'statue accept group 766', 'checkpoint countdown 893.AV14=60']},
    'leave': {'page': 'leave', 'cursor': None, 'native': ['close statue menu']},
}


def _int(value, name, minimum=0, maximum=1_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('invalid ' + name)
    return value


def _number(value, name, minimum=0):
    if type(value) not in (int, float) or not math.isfinite(value) or value < minimum:
        raise ValueError('invalid ' + name)
    return value


class StatueCoordinator:
    def __init__(self, profiles, begin_rest=None, end_rest=None, cost=None, clock=None):
        if not isinstance(profiles, dict) or set(profiles) != set(PLAYERS):
            raise ValueError('statue needs a profile for both players')
        self.profiles = profiles
        self._begin_rest = begin_rest
        self._end_rest = end_rest
        self.cost = cost
        self.clock = clock or (lambda: 0.0)
        self._menus = {}
        self._commands = {}
        self._revision = {player: 0 for player in PLAYERS}
        self._lock = RLock()

    def options(self):
        return deepcopy(MENU_OPTIONS)

    def open(self, player, statue_id):
        if player not in PLAYERS: raise ValueError('unsupported player identity')
        identifier(statue_id, 'statue id')
        with self._lock:
            if player in self._menus:
                raise ValueError('statue menu is already open for this player')
            if self.profiles[player].get('downed'):
                raise ValueError('a downed player cannot use a statue')
            self._menus[player] = {'player': player, 'statue_id': statue_id,
                                   'page': 'root', 'cursor': 0,
                                   'options': ['restore', 'save', 'level_up', 'rest', 'leave']}
            return deepcopy(self._menus[player])

    def state(self, player):
        if player not in PLAYERS: raise ValueError('unsupported player identity')
        return deepcopy(self._menus.get(player))

    def move(self, player, delta):
        if player not in PLAYERS: raise ValueError('unsupported player identity')
        if type(delta) is not int or abs(delta) > 4: raise ValueError('invalid cursor movement')
        menu = self._menus.get(player)
        if menu is None: raise ValueError('statue menu is not open')
        menu['cursor'] = max(0, min(len(menu['options']) - 1, menu['cursor'] + delta))
        return deepcopy(menu)

    def select(self, player, option=None):
        if player not in PLAYERS: raise ValueError('unsupported player identity')
        menu = self._menus.get(player)
        if menu is None: raise ValueError('statue menu is not open')
        if option is None: option = menu['options'][menu['cursor']]
        if option not in MENU_OPTIONS: raise ValueError('unknown statue option')
        if option == 'leave':
            del self._menus[player]
            return {'player': player, 'closed': True}
        if option == 'rest':
            return {'player': player, 'option': 'rest', 'page': 'rest',
                    'command': {'kind': 'statue_rest', 'player': player, 'statue': menu['statue_id']}}
        menu['page'] = MENU_OPTIONS[option]['page']
        menu['option'] = option
        return deepcopy(menu)

    def upgrade(self, player, attribute, points, command_id, expected_revision=None):
        if player not in PLAYERS: raise ValueError('unsupported player identity')
        if attribute not in ATTRIBUTES: raise ValueError('unknown character attribute')
        _int(points, 'upgrade points', 1, 99)
        identifier(command_id, 'command_id')
        if self.cost is None:
            raise ValueError('upgrade cost provider is not configured')
        with self._lock:
            old_command = self._commands.get((player, command_id))
            if old_command is not None:
                stored = old_command['request']
                if (stored['player'], stored['attribute'], stored['points']) != (player, attribute, points):
                    raise ValueError('command ID reused for a different statue upgrade')
                return deepcopy(old_command['result'])
            menu = self._menus.get(player)
            if menu is None or menu.get('page') != MENU_OPTIONS['level_up']['page']:
                raise ValueError('upgrade requires the statue level-up page')
            if expected_revision is not None and expected_revision != self._revision[player]:
                raise ValueError('statue writer has stale character revision')
            profile = self.profiles[player]
            old = profile['attributes'][ATTRIBUTES.index(attribute)]
            if old + points > MAX_ATTRIBUTE:
                raise ValueError('character attribute exceeds the original cap')
            if profile['level'] + 1 > MAX_LEVEL:
                raise ValueError('character level exceeds the original cap')
            cost = self.cost(deepcopy(profile), attribute, points)
            _number(cost, 'upgrade cost', 0)
            if profile['currency'] < cost:
                raise ValueError('insufficient tree blood for the upgrade')
            request = {'player': player, 'attribute': attribute, 'points': points, 'cost': cost}
            before = {'attribute': old, 'level': profile['level'], 'currency': profile['currency']}
            profile['attributes'][ATTRIBUTES.index(attribute)] = old + points
            profile['level'] += 1
            profile['currency'] -= cost
            self._revision[player] += 1
            result = {'applied': True, 'player': player, 'attribute': attribute, 'points': points,
                      'cost': cost, 'before': before,
                      'after': {'attribute': old + points, 'level': profile['level'],
                                'currency': profile['currency']},
                      'revision': self._revision[player]}
            self._commands[(player, command_id)] = {'request': request, 'result': deepcopy(result)}
            return result

    def rest(self, player, command_id):
        if player not in PLAYERS: raise ValueError('unsupported player identity')
        identifier(command_id, 'command_id')
        menu = self._menus.get(player)
        if menu is None: raise ValueError('statue menu is not open')
        if self._begin_rest is None: raise ValueError('rest coordinator is not configured')
        key = ('rest', player, command_id)
        if key in self._commands:
            return deepcopy(self._commands[key])
        plans = self._begin_rest(player, command_id)
        result = {'player': player, 'command_id': command_id, 'rest': True,
                  'reset_plans': list(plans)}
        self._commands[key] = deepcopy(result)
        return result

    def finish_rest(self, player):
        if player not in PLAYERS: raise ValueError('unsupported player identity')
        if self._end_rest is None: raise ValueError('rest coordinator is not configured')
        result = self._end_rest(player)
        return True if result is None else result

    def close(self, player):
        if player not in PLAYERS: raise ValueError('unsupported player identity')
        return self._menus.pop(player, None) is not None

    def view(self):
        return {'schema': SCHEMA, 'options': self.options(),
                'players': {player: {'menu': self.state(player), 'revision': self._revision[player],
                                     'level': self.profiles[player]['level'],
                                     'currency': self.profiles[player]['currency'],
                                     'attributes': list(self.profiles[player]['attributes'])}
                            for player in PLAYERS}}
