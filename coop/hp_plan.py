"""Offline source-side HP doubling plan for enemies and Boss bars.

The authority applies durability once where the original game writes an
enemy's maximum/current HP, not by halving every damage packet. The plan is
derived from the already-audited 539 AV7 write sites and the 13 Boss HP bars
(opcode 84 maximum sites), so a runtime adapter can act on exact sites and
refuse the ones that must not be doubled.

This module performs no game access. It validates the extracted data, assigns
each site one action (apply / scale with maximum / inherit / do not apply /
review), and keeps a per-(resource, epoch) ledger so a reconnect or a repeated
join cannot scale the same source twice.
"""

import json
import math
from pathlib import Path

SCHEMA = 'bloodroot.hp_scaling_plan.v1'
FACTOR = 2
PLAYER_HP_BAR_OI = 718
APPLY = 'apply'
SCALE_WITH_MAX = 'scale_with_max'
INHERIT = 'inherit'
DO_NOT_APPLY = 'do_not_apply'
REVIEW = 'review'


def _load(path):
    value = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(value, dict):
        raise ValueError('HP source report must be an object')
    return value


def _site_mode(bucket, subtype):
    if bucket == 'init':
        return APPLY
    if bucket == 'phase_reset':
        if subtype in ('native_multiplier', 'debug_override', 'invincible_sentinel'):
            return DO_NOT_APPLY
        if subtype in ('phase_fraction_of_max_div4', 'phase_fraction_of_max_div2'):
            return SCALE_WITH_MAX
        return APPLY
    if bucket == 'heal_regen':
        return SCALE_WITH_MAX
    if bucket == 'summon_copy':
        return INHERIT
    if bucket == 'scripted_kill':
        return DO_NOT_APPLY
    if bucket == 'display_or_bar':
        return DO_NOT_APPLY
    return REVIEW


def _divisor(subtype):
    if subtype == 'phase_fraction_of_max_div4':
        return 4
    if subtype == 'phase_fraction_of_max_div2':
        return 2
    return None


class Site:
    __slots__ = ('resource', 'group', 'runtime_offset', 'target_oi', 'target_name', 'family',
                 'bucket', 'subtype', 'mode', 'divisor', 'native_multiplier', 'global_facts', 'key')

    def __init__(self, row, family):
        self.resource = row['resource']
        self.group = row['group']
        self.runtime_offset = row['runtime_offset']
        self.target_oi = row['target_oi']
        self.target_name = row.get('target_name', '')
        self.family = family
        self.bucket = row['bucket']
        self.subtype = row.get('subtype') or row['bucket']
        self.mode = _site_mode(self.bucket, self.subtype)
        self.divisor = _divisor(self.subtype)
        self.native_multiplier = self.subtype == 'native_multiplier'
        self.global_facts = list((row.get('features') or {}).get('global_facts') or [])
        self.key = '%d:%d:%d:%d' % (self.resource, self.group, self.runtime_offset, self.target_oi)

    def as_dict(self):
        return {'key': self.key, 'resource': self.resource, 'group': self.group,
                'runtime_offset': self.runtime_offset, 'target_oi': self.target_oi,
                'target_name': self.target_name, 'family': self.family, 'bucket': self.bucket,
                'subtype': self.subtype, 'mode': self.mode, 'divisor': self.divisor,
                'native_multiplier': self.native_multiplier, 'global_facts': self.global_facts}


class HealthScalingPlan:
    """A deterministic plan over audited sites; no guessed write addresses."""

    def __init__(self, families, sites, bars, hp_sources, factor=FACTOR):
        if factor != FACTOR:
            raise ValueError('this plan only supports a two-player factor')
        self.factor = factor
        self.families = families
        self.sites = sites
        self.bars = bars
        self.hp_sources = hp_sources

    @classmethod
    def from_reports(cls, family_path, boss_path, factor=FACTOR):
        family = _load(family_path)
        boss = _load(boss_path)
        if family.get('schema') != 'bloodroot.r1.enemy_families.v1':
            raise ValueError('unexpected enemy family report')
        if family.get('family_count') != len(family.get('families', [])):
            raise ValueError('enemy family report count differs')
        raw_sites = _load(Path(family_path).with_name('av7-set-classification.json'))
        if raw_sites.get('schema') != 'bloodroot.r1.av7_set_classification.v1':
            raise ValueError('unexpected AV7 classification report')
        families = {item['family_id']: item for item in family['families']}
        if len(families) != family['family_count']:
            raise ValueError('duplicate enemy family identity')
        sites = []
        for row in raw_sites['sites']:
            family_id = (row.get('features') or {}).get('family')
            if family_id not in families:
                raise ValueError('AV7 site names an unknown family')
            sites.append(Site(row, family_id))
        if len(sites) != raw_sites['total_sites'] or len(sites) != 539:
            raise ValueError('AV7 site count changed')
        bars = BossBars.from_report(boss)
        return cls(families, sites, bars, family.get('hp_sources', []), factor)

    def summary(self):
        modes = {}
        for site in self.sites:
            modes[site.mode] = modes.get(site.mode, 0) + 1
        return {'schema': SCHEMA, 'factor': self.factor, 'families': len(self.families),
                'sites': len(self.sites), 'modes': modes, 'boss_bars': len(self.bars.bars),
                'shared_bar_sources': len(self.bars.shared_sources),
                'live_hp_bars': [bar.oi for bar in self.bars.live_bars]}

    def family(self, family_id):
        item = self.families.get(family_id)
        if item is None:
            raise ValueError('unknown enemy family')
        rows = [site for site in self.sites if site.family == family_id]
        members = set(item['q3_members'])
        return {'family_id': family_id, 'members': list(item['q3_members']),
                'hp_holders': list(item['q3_hp_holders']),
                'init_sites': [site.as_dict() for site in rows if site.bucket == 'init' and site.mode == APPLY],
                'phase_sites': [site.as_dict() for site in rows
                                if site.bucket == 'phase_reset' and site.mode in (APPLY, SCALE_WITH_MAX)],
                'inherited_sites': [site.as_dict() for site in rows if site.mode == INHERIT],
                'blocked_sites': [site.as_dict() for site in rows if site.mode == DO_NOT_APPLY],
                'review_sites': [site.as_dict() for site in rows if site.mode == REVIEW],
                'native_double_gate': self.native_double_gate(family_id),
                'hp_sources': [row for row in self.hp_sources if row.get('target_oi') in members]}

    def native_double_gate(self, family_id):
        """Return the original AV7 multiplier gate, when one is proven.

        OI781 has a native G19 greater-than-14 gate around an AV7 doubling.
        Scaling it again would produce x4, so the runtime must treat that
        family as already multiplied and skip its own source doubling.
        """
        for site in self.sites:
            if site.family != family_id:
                continue
            for fact in site.global_facts:
                if fact.get('global') == 19 and fact.get('cmp') == 4 and fact.get('value') == 14:
                    return {'global': 19, 'cmp': 'greater', 'value': 14,
                            'effect': 'native_multiplier_present'}
        return None

    def site(self, key):
        for site in self.sites:
            if site.key == key:
                return site
        raise ValueError('unknown AV7 site')

    def actions_for(self, family_id, resource=None):
        rows = [site for site in self.sites if site.family == family_id]
        if resource is not None:
            rows = [site for site in rows if site.resource == resource]
        return [site.as_dict() for site in rows]

    def families_with_hp_holders(self):
        return sorted(family for family, item in self.families.items() if item['q3_hp_holders'])


class BossBar:
    __slots__ = ('oi', 'name', 'resources', 'layers', 'sources', 'live_hp', 'opcode84',
                 'maximum_sites', 'value_sites')

    def __init__(self, row):
        self.oi = row['oi']
        self.name = row['name']
        self.resources = tuple(row['resources_with_static_placement'])
        self.layers = tuple(row.get('static_layers') or [])
        self.maximum_sites = row.get('maximum_sites') or []
        self.value_sites = row.get('value_sites') or []
        sources = set()
        for site in self.maximum_sites:
            for read in site.get('av_reads') or []:
                if read.get('is_qualifier'):
                    continue
                sources.add((read['oi'], read['av']))
        self.sources = tuple(sorted(sources))
        self.live_hp = any(av == 7 for _, av in self.sources)
        self.opcode84 = (row.get('action_opcode_census') or {}).get('84', 0)

    def as_dict(self):
        return {'oi': self.oi, 'name': self.name, 'resources': list(self.resources),
                'layers': list(self.layers), 'sources': [list(item) for item in self.sources],
                'live_hp': self.live_hp, 'opcode84': self.opcode84}


class BossBars:
    def __init__(self, bars):
        self.bars = bars
        readers = {}
        for bar in bars:
            for source in bar.sources:
                readers.setdefault(source, []).append(bar.oi)
        self.readers = readers
        self.shared_sources = {source: ois for source, ois in readers.items() if len(ois) > 1}
        self.live_bars = [bar for bar in bars if bar.live_hp]

    @classmethod
    def from_report(cls, report):
        raw = report.get('boss_hp_bars')
        if not isinstance(raw, list) or len(raw) != 13:
            raise ValueError('Boss HP bar report must contain thirteen bars')
        bars = [BossBar(row) for row in raw]
        if any(bar.oi == PLAYER_HP_BAR_OI for bar in bars):
            raise ValueError('player HP gauge must not be treated as a Boss bar')
        if len({bar.oi for bar in bars}) != 13:
            raise ValueError('duplicate Boss HP bar identity')
        for bar in bars:
            if not bar.layers or any(not 0 <= layer <= 31 for layer in bar.layers):
                raise ValueError('Boss HP bar has an invalid static layer')
            if bar.opcode84 < 1:
                raise ValueError('Boss HP bar has no maximum write')
        return cls(bars)

    def maximum_sites(self):
        rows = []
        for bar in self.bars:
            for site in bar.maximum_sites:
                rows.append({'bar': bar.oi, 'resource': site['resource'], 'group': site['group'],
                             'runtime_offset': site['runtime_offset'], 'text': site.get('text', '')})
        return rows

    def opcode84_plan(self, resource, epoch, phase_id, ledger):
        """Scale the counter's opcode-84 maximum once per bar phase.

        This is the narrow Boss-bar write: it changes only the displayed
        maximum, while the enemy's own AV7 is scaled by the lifecycle plan.
        """
        plans = []
        for site in self.maximum_sites():
            if site['resource'] != resource:
                continue
            if not ledger.claim(resource, epoch, 'bar84', site['bar'], phase_id, site['runtime_offset']):
                continue
            plans.append({'kind': 'scale_counter_max', 'resource': resource, 'bar': site['bar'],
                          'group': site['group'], 'runtime_offset': site['runtime_offset'],
                          'factor': 2, 'opcode': 84})
        return plans

    def source_scale_plan(self, resource, epoch, ledger):
        """Scale a setting AV once, before the bar reads it (optional source path)."""
        plans = []
        for source in sorted(self.readers):
            if source[1] == 7:
                continue
            if not ledger.claim(resource, epoch, 'bar-source', source[0], source[1]):
                continue
            plans.append({'kind': 'scale_av', 'resource': resource, 'oi': source[0], 'av': source[1],
                          'factor': 2, 'readers': list(self.readers[source])})
        return plans

    def live_plan(self, entity_key, maximum):
        if not isinstance(maximum, (int, float)) or not math.isfinite(maximum) or maximum <= 0:
            raise ValueError('invalid scaled enemy maximum')
        return [{'kind': 'bar_live_max', 'entity': entity_key, 'oi': bar.oi,
                 'maximum': maximum, 'opcode': 84} for bar in self.live_bars]


class DoublingLedger:
    """Per-(resource, epoch) exactly-once claims for source scaling."""

    def __init__(self):
        self._epochs = {}

    def begin(self, resource, epoch):
        if type(resource) is not int or not 0 <= resource <= 20:
            raise ValueError('invalid resource for HP scaling')
        if type(epoch) is not int or epoch < 0:
            raise ValueError('invalid population epoch for HP scaling')
        self._epochs.setdefault((resource, epoch), set())
        return (resource, epoch)

    def claim(self, resource, epoch, scope, *parts):
        bucket_key = self.begin(resource, epoch)
        if not isinstance(scope, str) or not scope:
            raise ValueError('invalid doubling scope')
        key = (scope,) + tuple(str(part) for part in parts)
        bucket = self._epochs[bucket_key]
        if key in bucket:
            return False
        bucket.add(key)
        return True

    def snapshot(self):
        return {'%d:%d' % key: sorted(map(str, values)) for key, values in sorted(self._epochs.items())}
