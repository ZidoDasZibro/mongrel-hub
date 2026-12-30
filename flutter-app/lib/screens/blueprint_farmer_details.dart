part of 'blueprint_farmer_screen.dart';

Widget _muted(String text) => bpMuted(text);
Widget _primary(String text, {double size = 13}) => bpPrimary(text, size: size);
Widget _line(String text, {Color color = MongrelTheme.textSecondary}) => bpLine(text, color: color);
Widget _panel(String title, Widget child, {Color? color, EdgeInsets padding = const EdgeInsets.all(16)}) =>
    bpPanel(title, child, color: color, padding: padding);
Widget _badge(String text, Color color) => bpBadge(text, color);
Color _statusColor(dynamic status) => bpStatusColor(status);
Widget _status(BpMap m) => bpStatus(m);
Widget _metric(String value, String label, {Color color = MongrelTheme.textPrimary}) =>
    bpMetric(value, label, color: color);
Widget _button(String text, IconData icon, VoidCallback? onPressed, {bool primary = false, Key? key}) =>
    bpButton(text, icon, onPressed, primary: primary, key: key);
Widget _choice(String text, bool selected, VoidCallback onTap, {Key? key}) =>
    bpChoice(text, selected, onTap, key: key);
Widget _dropdown({required String value, required Map<String, String> items, required ValueChanged<String>? onChanged, Key? key}) =>
    bpDropdown(value: value, items: items, onChanged: onChanged, key: key);
Widget _banner(String text, Color color, {VoidCallback? onClose, Widget? action}) =>
    bpBanner(text, color, onClose: onClose, action: action);
InputDecoration _input(String hint) => bpInput(hint);
typedef _Disclosure = BlueprintDisclosure;

extension _BlueprintDetails on _BlueprintFarmerScreenState {
  Widget _planView() {
    final p = plan;
    if (p == null) {
      return _panel(
        'Farming plan',
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 45, horizontal: 12),
          child: Column(children: [
            const Icon(Icons.route_outlined,
                size: 48, color: MongrelTheme.accentDim),
            const SizedBox(height: 16),
            _primary(
                planLoading
                    ? 'Calculating farming plan…'
                    : 'Choose a blueprint',
                size: 20),
            const SizedBox(height: 8),
            const Text(
                'Search above or select a blueprint from the catalog. The planner uses your logged missions and the reputation ranks you set.',
                textAlign: TextAlign.center,
                style:
                    TextStyle(color: MongrelTheme.textSecondary, height: 1.5)),
            if (selected != null && !planLoading) ...[
              const SizedBox(height: 12),
              _button('RETRY', Icons.refresh, _loadPlan),
            ],
          ]),
        ),
      );
    }
    final b = p.blueprint, o = p.ownership, r = p.recommended;
    final id = '${b['id']}';
    final owned = o['owned'] == true;
    final tracking = session?.target['id'] == b['id'];
    final m = bpMap(r['mission']);
    final steps = bpList(r['steps']);
    final grinds = bpList(r['grinds']);
    final tiers = bpList(b['tiers']);
    const gap = SizedBox(height: 10);

    return Column(
      key: ValueKey('bp-plan-$id'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Container(
          padding: const EdgeInsets.all(16),
          decoration: const BoxDecoration(
            gradient:
                LinearGradient(colors: [Color(0xFF102B37), Color(0xFF09151D)]),
            border:
                Border(top: BorderSide(color: MongrelTheme.accent, width: 2)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                  [
                    bpText(b['category']),
                    bpText(b['subtype']),
                    bpText(b['manufacturer'])
                  ].where((x) => x.isNotEmpty).join('  //  ').toUpperCase(),
                  style: MongrelTheme.monoStyle(
                      size: 10, color: MongrelTheme.accent)),
              const SizedBox(height: 8),
              _primary(bpText(b['name']), size: 25),
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  _button(
                      owned ? 'OWNED' : 'MARK AS OWNED',
                      owned ? Icons.check_circle : Icons.check_circle_outline,
                      mutating ? null : () => _setOwned(id, !owned),
                      key: const ValueKey('bp-toggle-owned')),
                  if (o['manual'] == true)
                    _button(
                        'RESET OWNERSHIP',
                        Icons.undo,
                        mutating
                            ? null
                            : () => _mutate('owned', () async {
                                  await api.resetBlueprintOwned(id);
                                })),
                  _button(
                      tracking ? 'TRACKING' : 'TRACK THIS BLUEPRINT',
                      tracking ? Icons.my_location : Icons.track_changes,
                      tracking || mutating ? null : () => _track(id),
                      primary: !tracking,
                      key: const ValueKey('bp-track')),
                ],
              ),
              if (owned)
                _line(
                    'Ownership: ${bpText(o['source'])}${o['received_at'] != null ? ' · received ${bpDate(o['received_at'])}' : ''}'),
              const SizedBox(height: 12),
              Wrap(
                spacing: 10,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  _muted('Preferred system'),
                  SizedBox(
                    width: 245,
                    child: _dropdown(
                      key: const ValueKey('bp-system'),
                      value: system,
                      items: const {
                        '': 'Automatic (last logged location)',
                        'Stanton': 'Stanton',
                        'Pyro': 'Pyro',
                        'Nyx': 'Nyx',
                      },
                      onChanged: (v) {
                        updateView(() => system = v);
                        unawaited(_loadPlan());
                      },
                    ),
                  ),
                  if (planLoading)
                    const SizedBox(
                        width: 16,
                        height: 16,
                        child: CircularProgressIndicator(strokeWidth: 2)),
                ],
              ),
            ],
          ),
        ),
        gap,
        _panel(
          'Smartest path',
          Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              _primary(p.summary, size: 18),
              if (r.isNotEmpty) ...[
                const SizedBox(height: 12),
                Wrap(
                    spacing: 8,
                    runSpacing: 6,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      _status(m),
                      if (r['conditional'] == true)
                        _muted('Conditional estimate'),
                      if (bpInt(m['tiers_needed']) > 0)
                        _muted(
                            '${m['tiers_needed']} reputation tier${bpInt(m['tiers_needed']) == 1 ? '' : 's'} needed'),
                    ]),
                const SizedBox(height: 14),
                Wrap(spacing: 8, runSpacing: 8, children: [
                  _metric('${steps.length}', 'Route steps'),
                  _metric(bpNum(r['grind_runs']), 'Estimated reputation runs',
                      color: bpInt(r['grind_runs']) > 0
                          ? MongrelTheme.statusWarn
                          : MongrelTheme.statusOk),
                  _metric(bpNum(r['expected_farm_runs']),
                      'Expected blueprint runs'),
                  _metric(bpMoney(m['auec']), 'Payment per completion'),
                  if (m['expected_minutes'] != null &&
                      m['expected_minutes'] != 0)
                    _metric('${bpNum(m['expected_minutes'])} min',
                        'Expected farming time from your logs'),
                ]),
                const SizedBox(height: 18),
                _steps(steps, '$id-main'),
                if (grinds.isNotEmpty) ...[
                  const SizedBox(height: 6),
                  Text('BEST REPUTATION-GRINDING MISSIONS',
                      style: MongrelTheme.monoStyle(
                          size: 11,
                          color: MongrelTheme.statusWarn,
                          weight: FontWeight.w700)),
                  const SizedBox(height: 8),
                  for (final g in grinds) ...[
                    _primary(bpText(g['label']), size: 12),
                    if (g['assumed_start'] == true)
                      _line('Assumes the lowest rank.'),
                    for (final gs in bpList(g['steps'])) _grindRow(gs),
                    const SizedBox(height: 6),
                  ],
                ],
              ],
            ],
          ),
        ),
        if (guidance != null && guidance!['eligible'] != true) ...[
          gap,
          _guidanceCard(guidance!),
        ],
        if (p.reputation.isNotEmpty) ...[
          gap,
          _panel(
            'Your reputation for these missions',
            Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                _muted(
                    'Editable profile. Inferred values are minimum ranks derived from your mission history.'),
                const SizedBox(height: 12),
                _repGrid(p.reputation, 'plan'),
              ],
            ),
          ),
        ],
        if (p.alternatives.isNotEmpty) ...[
          gap,
          _panel(
            'Alternative routes',
            Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                for (var i = 0; i < p.alternatives.length; i++)
                  _Disclosure(
                    key: ValueKey('$id-alt-$i'),
                    title: bpText(p.alternatives[i]['title']) +
                        (p.alternatives[i]['estimated_total_runs'] != null
                            ? ' · ~${bpNum(p.alternatives[i]['estimated_total_runs'])} total runs'
                            : ''),
                    trailing: Align(
                        alignment: Alignment.centerRight,
                        child: _status(p.alternatives[i])),
                    child: _steps(
                        bpList(p.alternatives[i]['steps']), '$id-alt-$i'),
                  ),
              ],
            ),
          ),
        ],
        gap,
        _panel(
          'Direct drop sources (${p.sources.length})',
          Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (p.sources.isEmpty)
                _muted('No current mission in SCMDB awards this blueprint.'),
              for (var i = 0; i < p.sources.length && i < sourceLimit; i++)
                _source(p.sources[i], '$id-source-$i'),
              if (p.sources.length > sourceLimit)
                Align(
                  alignment: Alignment.centerLeft,
                  child: _button('SHOW MORE MISSIONS', Icons.expand_more,
                      () => updateView(() => sourceLimit += 30)),
                ),
              const SizedBox(height: 8),
              _muted(
                  'Other loot sources: none are listed in the SCMDB dataset.'),
            ],
          ),
        ),
        if (tiers.isNotEmpty) ...[
          gap,
          _panel(
            'Crafting',
            _Disclosure(
              key: ValueKey('$id-crafting'),
              title: 'Crafting materials',
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  for (final t in tiers) ...[
                    const SizedBox(height: 6),
                    _primary('Tier ${t['tier']}'),
                    for (final material in bpList(t['materials']))
                      _line(
                          '${bpText(material['slot'])}: ${bpList(material['options']).map((x) => '${bpText(x['name'])} × ${bpNum(x['quantity'])}${x['min_quality'] != null && x['min_quality'] != 0 ? ' (min. quality ${bpNum(x['min_quality'])})' : ''}').join(' or ')}'),
                  ],
                ],
              ),
            ),
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
          ),
        ],
        const SizedBox(height: 6),
        for (final n in bpStrings(p.data['notes'])) _line(n),
      ],
    );
  }

  Widget _grindRow(BpMap g) {
    final best = bpMap(g['best']);
    return Container(
      margin: const EdgeInsets.only(top: 6),
      padding: const EdgeInsets.all(10),
      color: const Color(0xFF061017),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('${bpText(g['from_rank'])} → ${bpText(g['to_rank'])}',
              style: MongrelTheme.monoStyle(
                  size: 10, color: MongrelTheme.statusWarn, spacing: 0)),
          const SizedBox(height: 5),
          if (best.isEmpty)
            _muted('No accessible contract found')
          else ...[
            _primary(bpText(best['title'])),
            _line([
              '${bpNum(best['rep'])} rep per completion',
              '~${bpNum(best['runs'] ?? g['runs'])} runs',
              bpMoney(best['auec']),
              bpStrings(best['systems']).join(', '),
              if (g['estimated_minutes'] != null)
                '~${bpNum(g['estimated_minutes'])} min',
            ].where((x) => x.isNotEmpty).join(' · ')),
          ],
        ],
      ),
    );
  }

  Widget _steps(List<BpMap> steps, String prefix) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (var i = 0; i < steps.length; i++)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Container(
                    width: 30,
                    height: 30,
                    alignment: Alignment.center,
                    decoration: ShapeDecoration(
                      color: (steps[i]['type'] == 'farm'
                              ? MongrelTheme.statusOk
                              : MongrelTheme.accent)
                          .withValues(alpha: .12),
                      shape: BeveledRectangleBorder(
                        borderRadius:
                            const BorderRadius.all(Radius.circular(6)),
                        side: BorderSide(
                            color: steps[i]['type'] == 'farm'
                                ? MongrelTheme.statusOk
                                : MongrelTheme.accentDim),
                      ),
                    ),
                    child: Text('${i + 1}'.padLeft(2, '0'),
                        style: MongrelTheme.monoStyle(
                            size: 11,
                            color: steps[i]['type'] == 'farm'
                                ? MongrelTheme.statusOk
                                : MongrelTheme.accent,
                            spacing: 0)),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        _primary(bpText(steps[i]['title']), size: 14),
                        _line(bpText(steps[i]['detail'])),
                        if (bpStrings(steps[i]['locations']).isNotEmpty)
                          _line(bpStrings(steps[i]['locations'])
                              .take(5)
                              .join(', ')),
                        if (steps[i]['auec'] != null)
                          _line(bpMoney(steps[i]['auec']),
                              color: MongrelTheme.textPrimary),
                        if (bpList(steps[i]['alternatives']).isNotEmpty)
                          _Disclosure(
                            key: ValueKey('$prefix-step-$i'),
                            title: 'Alternative reputation missions',
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              children: [
                                for (final a
                                    in bpList(steps[i]['alternatives']))
                                  _line(
                                      '${bpText(a['title'])} — ${bpNum(a['rep'])} rep · ${bpStrings(a['systems']).join(', ')} · ${bpMoney(a['auec'])}'),
                              ],
                            ),
                          ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
        ],
      );

  String _requirement(BpMap r) {
    final alternatives = bpList(r['alternatives']);
    final all = alternatives.isNotEmpty ? alternatives : [r];
    return all.map((o) {
      final min = bpMap(o['min']), max = bpMap(o['max']);
      return '${bpText(o['label'])}: ${bpText(min['name'], 'No minimum')}'
          '${min.isNotEmpty ? ' (${bpNum(min['min'])})' : ''}'
          '${max['name'] != null ? ' · up to ${max['name']}' : ''}';
    }).join('  OR  ');
  }

  Widget _source(BpMap m, String key) {
    final d = bpMap(m['drop']);
    final h = bpMap(m['history']);
    final flags = <String>[
      m['once_only'] == true ? 'One-time' : 'Repeatable',
      if (m['illegal'] == true) 'Illegal',
      if (m['shareable'] == true) 'Shareable',
      if (m['hidden'] == true) 'Hidden in mobiGlas',
      if (m['parent_id'] != null && m['parent_id'] != '')
        'Sub-contract of ${bpText(m['parent_title'], bpText(m['parent_name'], 'another mission'))}',
      if (m['cooldown'] != null && m['cooldown'] != 0)
        'Cooldown: ${m['cooldown']}',
    ];
    final details = <String>[
      for (final p in bpList(m['prerequisites']))
        '${p['confirmed'] == true ? '✓' : '?'} ${bpText(p['title'])}${bpList(p['missions']).isNotEmpty ? ': ${bpList(p['missions']).map((x) => bpText(x['title'])).toSet().take(5).join(', ')}' : ''}',
      if (bpList(m['linked_intros']).isNotEmpty)
        'Related intro (not required): ${bpList(m['linked_intros']).map((x) => bpText(x['title'])).toSet().take(4).join(', ')}',
      for (final l in bpList(m['lockouts']))
        'Reputation lockout: ${bpText(l['label'])} ${bpText(bpMap(l['min'])['name'])} – ${bpText(bpMap(l['max'])['name'])}',
      if (bpList(m['crime']).isNotEmpty)
        'CrimeStat: ${bpList(m['crime']).map((c) => '${c['min']}–${c['max']}').join(', ')}',
      if (bpStrings(m['terminals']).isNotEmpty)
        'Contract terminals: ${bpStrings(m['terminals']).join(', ')}',
      if (m['time_limit'] != null && m['time_limit'] != 0)
        'SCMDB time limit: ${m['time_limit']}',
      if (m['buy_in'] != null && m['buy_in'] != 0)
        'Buy-in: ${bpMoney(m['buy_in'])}',
      if (m['known_issue'] != null &&
          m['known_issue'] != false &&
          m['known_issue'] != '')
        'SCMDB note: ${m['known_issue']}',
      if (d['known_issue'] != null &&
          d['known_issue'] != false &&
          d['known_issue'] != '')
        'SCMDB reports a known issue with this blueprint reward pool.',
      'Contract ID: ${bpText(m['debug_name'])}',
    ];
    final faction = bpText(m['faction']);
    final giver = bpText(m['giver'], bpText(m['faction'], 'Unknown giver'));

    final mission = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _primary(bpText(m['title']), size: 14),
        _line(giver +
            (faction.isNotEmpty && faction != giver ? ' · $faction' : '')),
        _line([bpText(m['type']), ...flags]
            .where((x) => x.isNotEmpty)
            .join(' · ')),
      ],
    );
    final unlock = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _status(m),
        const SizedBox(height: 3),
        if (bpList(m['requirements']).isEmpty)
          _line('No reputation requirement listed'),
        for (final r in bpList(m['requirements'])) _line(_requirement(r)),
        for (final reason in bpStrings(m['reasons']))
          _line(reason, color: MongrelTheme.statusWarn),
      ],
    );
    final drop = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(bpPct(d['estimated_chance']),
            style: MongrelTheme.monoStyle(
                size: 16,
                color: MongrelTheme.accent,
                weight: FontWeight.w700,
                spacing: 0)),
        _line('Estimated drop'),
        _line(
            '${d['pool_size'] ?? '?'} entries in pool · ${bpPct(d['pool_chance'])} pool chance'),
        _line('On ${bpText(d['trigger'], 'complete')}'),
      ],
    );
    final rewards = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _primary(bpMoney(m['auec'])),
        for (final r in bpList(m['rep']))
          _line('+${bpNum(r['amount'])} ${bpText(r['label'])}'),
      ],
    );
    final location = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _primary(bpPlace(m), size: 12),
        _line((bpInt(h['completed']) > 0
                ? '${h['completed']} completed by you'
                : 'No logged completions') +
            (h['median_minutes'] != null && h['median_minutes'] != 0
                ? ' · median ${bpNum(h['median_minutes'])} min'
                : '')),
      ],
    );

    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.fromLTRB(12, 12, 12, 2),
      decoration: BoxDecoration(
        color: const Color(0xFF061017),
        border: Border(
            left: BorderSide(color: _statusColor(m['status']), width: 2)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          LayoutBuilder(builder: (context, c) {
            if (c.maxWidth >= 850) {
              return Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(flex: 3, child: mission),
                  const SizedBox(width: 12),
                  Expanded(flex: 3, child: unlock),
                  const SizedBox(width: 12),
                  Expanded(flex: 2, child: drop),
                  const SizedBox(width: 12),
                  Expanded(flex: 2, child: rewards),
                  const SizedBox(width: 12),
                  Expanded(flex: 3, child: location),
                ],
              );
            }
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                mission,
                const SizedBox(height: 10),
                unlock,
                const SizedBox(height: 10),
                Wrap(spacing: 20, runSpacing: 10, children: [
                  SizedBox(
                      width: c.maxWidth >= 400
                          ? (c.maxWidth - 20) / 2
                          : c.maxWidth,
                      child: drop),
                  SizedBox(
                      width: c.maxWidth >= 400
                          ? (c.maxWidth - 20) / 2
                          : c.maxWidth,
                      child: rewards),
                ]),
                const SizedBox(height: 10),
                location,
              ],
            );
          }),
          _Disclosure(
            key: ValueKey(key),
            title: 'Details',
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [for (final text in details) _line(text)],
            ),
          ),
        ],
      ),
    );
  }
}

class _ReputationCard extends StatefulWidget {
  final BpMap rep;
  final _BlueprintFarmerScreenState parent;
  const _ReputationCard({super.key, required this.rep, required this.parent});
  @override
  State<_ReputationCard> createState() => _ReputationCardState();
}

class _ReputationCardState extends State<_ReputationCard> {
  late final TextEditingController exact;
  BpMap? farm;
  bool farmLoading = false;
  String? localError;

  @override
  void initState() {
    super.initState();
    exact = TextEditingController(
        text: widget.rep['exact'] == true ? '${widget.rep['value']}' : '');
  }

  @override
  void didUpdateWidget(covariant _ReputationCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.rep['value'] != widget.rep['value'] ||
        oldWidget.rep['exact'] != widget.rep['exact'] ||
        oldWidget.rep['source'] != widget.rep['source']) {
      exact.text = widget.rep['exact'] == true ? '${widget.rep['value']}' : '';
      farm = null;
    }
  }

  @override
  void dispose() {
    exact.dispose();
    super.dispose();
  }

  Future<void> _save(Future<Map<String, dynamic>> Function() action) async {
    setState(() => localError = null);
    await widget.parent._mutate('reputation', () async {
      await action();
    }, success: 'Reputation saved');
  }

  void _saveExact() {
    final value = num.tryParse(exact.text.trim());
    if (value == null || !value.isFinite) {
      setState(() => localError = 'Enter a valid reputation value');
      return;
    }
    if (value < -10000000 || value > 100000000) {
      setState(() => localError =
          'Reputation must be between -10,000,000 and 100,000,000');
      return;
    }
    unawaited(_save(() => widget.parent.api
        .setBlueprintReputationValue('${widget.rep['id']}', value)));
  }

  Future<void> _loadFarm() async {
    setState(() {
      farmLoading = true;
      localError = null;
    });
    try {
      final d = await widget.parent.api
          .blueprintReputationFarm('${widget.rep['id']}');
      if (mounted) setState(() => farm = d);
    } catch (e) {
      if (mounted) setState(() => localError = '$e');
    } finally {
      if (mounted) setState(() => farmLoading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final r = widget.rep;
    final p = widget.parent;
    final id = '${r['id']}';
    final manual = r['source'] == 'manual';
    final ranks = bpList(r['ranks']);
    final index = r['index'];
    final current = index is int && index >= 0 && index < ranks.length
        ? '${ranks[index]['id']}'
        : '';
    final inferred = bpMap(r['inferred']);
    final status = r['value'] == null
        ? 'Unknown — set your rank'
        : '${manual ? 'Set by you' : 'Inferred from logs'}: ${bpText(r['rank'])} (${r['exact'] == true ? '' : 'at least '}${bpNum(r['value'])} rep)';
    final options = <String, String>{
      '': r['value'] == null ? 'Set faction rank…' : 'Change rank…',
      for (final k in ranks)
        '${k['id']}': '${bpText(k['name'])} — ${bpNum(k['min'])}',
    };

    double? progress;
    if (index is int &&
        index >= 0 &&
        index < ranks.length &&
        r['value'] is num) {
      if (index == ranks.length - 1) {
        progress = 1;
      } else {
        final lo = ranks[index]['min'], hi = ranks[index + 1]['min'];
        if (lo is num && hi is num && hi > lo) {
          progress =
              (((r['value'] as num) - lo) / (hi - lo)).clamp(0, 1).toDouble();
        }
      }
    }

    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: const Color(0xFF061017),
        border: Border.all(color: MongrelTheme.panelBorder),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Wrap(
            spacing: 8,
            runSpacing: 3,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              _primary(bpText(r['faction']), size: 14),
              _muted(bpText(r['scope'])),
            ],
          ),
          const SizedBox(height: 6),
          _muted(status),
          if (progress != null) ...[
            const SizedBox(height: 8),
            LinearProgressIndicator(
              value: progress,
              minHeight: 3,
              backgroundColor: MongrelTheme.panelBorder,
              color: MongrelTheme.accent,
            ),
          ],
          if (inferred.isNotEmpty)
            _line(
                'Log evidence: ${bpText(inferred['mission'])} requires ${bpText(inferred['rank'])} · ${bpDate(inferred['time'])}'),
          const SizedBox(height: 10),
          _dropdown(
            key: ValueKey('bp-rank-$id'),
            value: manual ? current : '',
            items: options,
            onChanged: p.mutating
                ? null
                : (v) {
                    if (v.isNotEmpty) {
                      unawaited(
                          _save(() => p.api.setBlueprintReputationRank(id, v)));
                    }
                  },
          ),
          _Disclosure(
            title: 'Exact reputation / reset',
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Row(children: [
                  Expanded(
                    child: TextField(
                      key: ValueKey('bp-exact-$id'),
                      controller: exact,
                      enabled: !p.mutating,
                      keyboardType: const TextInputType.numberWithOptions(
                          signed: true, decimal: true),
                      onSubmitted: (_) => _saveExact(),
                      style: const TextStyle(
                          color: MongrelTheme.textPrimary, fontSize: 13),
                      decoration: _input('Current rep'),
                    ),
                  ),
                  const SizedBox(width: 6),
                  _button('SAVE', Icons.check, p.mutating ? null : _saveExact,
                      key: ValueKey('bp-save-exact-$id')),
                ]),
                const SizedBox(height: 8),
                Wrap(spacing: 6, runSpacing: 6, children: [
                  if (manual)
                    _button(
                        'USE LOG INFERENCE',
                        Icons.undo,
                        p.mutating
                            ? null
                            : () => _save(
                                () => p.api.resetBlueprintReputation(id))),
                  _button(farmLoading ? 'LOADING…' : 'BEST REP MISSIONS',
                      Icons.trending_up, farmLoading ? null : _loadFarm),
                ]),
                if (farm != null) ...[
                  if (bpList(bpMap(farm!['path'])['steps']).isEmpty)
                    _line('No further rank listed.'),
                  for (final s in bpList(bpMap(farm!['path'])['steps']))
                    _line(
                        '${bpText(s['from_rank'])} → ${bpText(s['to_rank'])}: ${bpMap(s['best']).isNotEmpty ? '${bpText(bpMap(s['best'])['title'])} · ${bpNum(bpMap(s['best'])['rep'])} rep · ~${bpNum(bpMap(s['best'])['runs'])} runs' : 'No accessible contract found'}'),
                  if (bpMap(farm!['path'])['assumed_start'] == true)
                    _line('Assumes the lowest rank.'),
                ],
                if (localError != null)
                  _line(localError!, color: MongrelTheme.statusCrit),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

extension _BlueprintGuidance on _BlueprintFarmerScreenState {
  /// Numbered reputation checklist from GET /api/blueprint-farmer/guidance.
  Widget _guidanceCard(BpMap g) {
    final steps = bpStrings(g['steps']);
    final mission = bpMap(g['mission']);
    final status = bpText(g['status']);
    final trackLabel = bpText(g['track_label']);
    final required = g['required_rank'] == null
        ? (status == 'UNAVAILABLE' || status == 'NO_SOURCES' ? '—' : 'None')
        : bpText(g['required_rank']);
    final heading = status == 'UNKNOWN_REP'
        ? 'Confirm your faction rank to unlock this blueprint'
        : status == 'REP_NEEDED'
            ? 'Your rank is too low for the recommended mission'
            : 'No available mission route';
    return _panel(
      'Reputation guidance',
      Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _primary(heading, size: 16),
          const SizedBox(height: 12),
          Wrap(spacing: 8, runSpacing: 8, children: [
            _metric(bpText(g['current_rank'], 'Unknown'),
                'Current rank${trackLabel.isEmpty ? '' : ' · $trackLabel'}',
                color: MongrelTheme.statusWarn),
            _metric(required,
                'Required rank${mission.isEmpty ? '' : ' · ${bpText(mission['title'])}'}'),
          ]),
          const SizedBox(height: 12),
          for (var i = 0; i < steps.length; i++)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  SizedBox(
                    width: 24,
                    child: Text('${i + 1}.',
                        style: MongrelTheme.monoStyle(
                            size: 12,
                            color: MongrelTheme.accent,
                            weight: FontWeight.w700)),
                  ),
                  Expanded(child: _line(steps[i], color: MongrelTheme.textPrimary)),
                ],
              ),
            ),
          const SizedBox(height: 6),
          _muted('Use “Sync” after running contracts to refresh your inferred rank.'),
        ],
      ),
    );
  }
}
