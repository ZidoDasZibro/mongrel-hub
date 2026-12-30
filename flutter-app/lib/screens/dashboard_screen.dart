import 'dart:async';
import 'dart:math' as math;
import 'package:flutter/material.dart';
import '../theme/mongrel_theme.dart';
import '../widgets/cockpit_panel.dart';
import '../widgets/flight_instruments.dart';
import '../widgets/ship_hologram_3d.dart';
import '../services/hub_api.dart';
import '../services/hub_settings.dart';
import '../widgets/hub_connection_dialog.dart';
import '../widgets/group_panel.dart';
import '../widgets/lookup_panel.dart';
import '../widgets/mode_indicator.dart';
import 'blueprint_farmer_screen.dart';
import '../models/ship_meshes.dart';

class DashboardScreen extends StatefulWidget {
  final HubApi? api;

  /// Initial hub base URL (from saved settings). Ignored when [api] is given.
  final String? hubUrl;

  /// Discord session token from the login screen (null when not logged in).
  final String? token;
  const DashboardScreen({super.key, this.api, this.hubUrl, this.token});

  @override
  State<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends State<DashboardScreen> {
  late HubApi api = _createApi();

  HubApi _createApi() {
    final created =
        widget.api ?? HubApi(baseUrl: widget.hubUrl ?? defaultHubUrl());
    final token = widget.token;
    if (token != null && token.isNotEmpty) created.token = token;
    return created;
  }
  String mode = 'FLIGHT';
  Map<String, dynamic> telemetry = {};
  Map<String, dynamic> fleet = {};
  Map<String, dynamic> orgFleet = {};
  Map<String, dynamic> inventory = {};
  Map<String, dynamic> inventoryStatus = {};
  Map<String, dynamic> status = {};
  Map<String, dynamic> org = {};
  final Map<String, Map<String, dynamic>> extra = {};
  bool loading = true;
  Timer? _pollTimer;
  bool _pollingTelemetry = false;
  bool _refreshing = false;
  int _ticks = 0;

  static const modes = [
    'FLIGHT',
    'ON FOOT',
    'MINING',
    'BLUEPRINTS',
    'FLEET',
    'MAP',
    'ORG'
  ];
  bool _blueprintsOpened = false;
  Timer? _manualTabTimer;
  String? _suggestedTab;
  String? _lastKnownGameMode;

  int _failures = 0;
  bool _needsRefresh = false;
  final Set<String> _loadingModes = {};

  @override
  void initState() {
    super.initState();
    unawaited(_refresh());
    _schedulePoll();
  }

  void _schedulePoll() {
    _pollTimer?.cancel();
    if (!mounted) return;
    final seconds =
        _failures == 0 ? 1 : math.min(10, 1 << math.min(_failures, 4));
    _pollTimer = Timer(Duration(seconds: seconds), () async {
      _pollTimer = null;
      try {
        await _pollTelemetry();
        if (!mounted) return;
        _ticks++;
        if (_ticks % 15 == 0 || (_needsRefresh && _failures == 0)) {
          _needsRefresh = false;
          unawaited(_refresh());
        }
      } catch (_) {
        // The next scheduled poll will reconnect to the hub.
      } finally {
        _schedulePoll();
      }
    });
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    _pollTimer = null;
    _manualTabTimer?.cancel();
    api.close();
    super.dispose();
  }

  Future<void> _pollTelemetry() async {
    if (_pollingTelemetry || !mounted) return;
    _pollingTelemetry = true;
    try {
      final latest = await api.telemetryLatest();
      if (!mounted) return;
      if (latest['error'] != null) {
        _failures++;
        _needsRefresh = true;
      } else {
        _failures = 0;
      }
      setState(() => telemetry = latest);
    } catch (e) {
      _failures++;
      _needsRefresh = true;
      if (mounted) setState(() => telemetry = {'error': e.toString()});
    } finally {
      _pollingTelemetry = false;
    }
  }

  Future<void> _refresh() async {
    if (_refreshing || !mounted) return;
    _refreshing = true;
    try {
      final results = await Future.wait([
        api.telemetryLatest(),
        api.fleet(),
        api.inventory(),
        api.hubStatus(),
        api.orgFleet(),
        api.inventoryStatus(),
        api.orgStatus(),
      ]);
      if (mounted) {
        setState(() {
          telemetry = results[0];
          fleet = results[1];
          inventory = results[2];
          status = results[3];
          orgFleet = results[4];
          inventoryStatus = results[5];
          org = results[6];
          loading = false;
        });
      }
      if (mounted && mode != 'FLIGHT') await _loadMode(mode);
    } catch (_) {
      if (mounted) {
        _needsRefresh = true;
        setState(() => loading = false);
      }
    } finally {
      _refreshing = false;
    }
  }

  Future<void> _loadMode(String selected) async {
    final paths = switch (selected) {
      'MINING' => [
          '/api/mining/status',
          '/api/mining/hold',
          '/api/mining/blueprints',
          '/api/refinery/hold'
        ],
      'MAP' => ['/api/live-map/live', '/api/map/locations', '/api/map/lanes'],
      'ORG' => ['/api/org/status', '/api/org/ops', '/api/org/members'],
      _ => <String>[],
    };
    if (paths.isEmpty || !mounted || !_loadingModes.add(selected)) return;
    try {
      final results = await Future.wait(paths.map(api.get));
      if (!mounted) return;
      setState(() {
        for (var i = 0; i < paths.length; i++) {
          extra[paths[i]] = results[i];
        }
      });
    } catch (_) {
      // Keep the previous panel data; periodic polling retries.
    } finally {
      _loadingModes.remove(selected);
    }
  }

  Future<void> _openHubConnection() async {
    final chosen = await showHubConnectionDialog(context, api.baseUrl);
    if (chosen == null || !mounted || chosen == api.baseUrl) return;
    await _switchHub(chosen);
  }

  /// Points the dashboard, hologram and Blueprint Farmer at a new hub URL.
  Future<void> _switchHub(String url) async {
    final previous = api;
    final ownsPrevious = widget.api == null || !identical(previous, widget.api);
    setState(() {
      api = HubApi(baseUrl: url, token: previous.token);
      telemetry = {};
      fleet = {};
      orgFleet = {};
      inventory = {};
      inventoryStatus = {};
      status = {};
      org = {};
      extra.clear();
      _failures = 0;
      loading = true;
    });
    // Reset detection history when pointing at another hub.
    _lastKnownGameMode = null;
    _suggestedTab = null;
    if (ownsPrevious) previous.close();
    await HubSettings.save(url);
    if (!mounted) return;
    await _refresh();
    if (mounted) unawaited(_pollTelemetry());
  }

  void _selectModeManually(String selected) {
    _manualTabTimer?.cancel();
    _manualTabTimer = Timer(const Duration(seconds: 12), () {
      _manualTabTimer = null;
    });
    if (_suggestedTab == selected) _suggestedTab = null;
    _selectMode(selected);
  }

  void _onGameMode(String detected) {
    if (!mounted) return;
    const targets = {
      'flight': 'FLIGHT',
      'turret': 'FLIGHT',
      'fps': 'ON FOOT',
      'mining': 'MINING',
    };
    final target = targets[detected];
    if (target == null) {
      setState(() => _suggestedTab = null);
      return;
    }
    // A brief telemetry dropout should not move the user a second time
    // when the same gameplay mode returns.
    final recovered = _lastKnownGameMode == detected;
    _lastKnownGameMode = detected;
    if (recovered && mode == target) {
      setState(() => _suggestedTab = null);
      return;
    }
    if (_manualTabTimer?.isActive == true || recovered) {
      setState(() => _suggestedTab = mode == target ? null : target);
      return;
    }
    setState(() => _suggestedTab = null);
    if (mode != target) _selectMode(target);
  }

  void _selectMode(String selected) {
    setState(() {
      mode = selected;
      if (selected == 'BLUEPRINTS') _blueprintsOpened = true;
    });
    unawaited(_loadMode(selected));
  }

  Map<String, dynamic> get _ship => telemetryMap(telemetry['ship']);
  Map<String, dynamic> get _player => telemetryMap(telemetry['player']);
  bool get _telemetryLive =>
      telemetry['error'] == null &&
      (telemetry['status'] == 'live' || _ship.isNotEmpty || _player.isNotEmpty);

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: DecoratedBox(
          decoration: const BoxDecoration(
            gradient: RadialGradient(
              center: Alignment(0, -.5),
              radius: 1.3,
              colors: [Color(0xFF091923), MongrelTheme.background],
            ),
          ),
          child: Column(
            children: [
              _header(),
              Expanded(
                child: loading
                    ? const Center(
                        child: CircularProgressIndicator(
                            color: MongrelTheme.accent))
                    : Padding(
                        padding: const EdgeInsets.all(10),
                        child: Column(
                          children: [
                            if (mode != 'BLUEPRINTS') ...[
                              HeadingTape(
                                  heading: telemetryNumber(_ship['heading'] ??
                                      telemetry['heading'])),
                              const SizedBox(height: 10),
                            ],
                            Expanded(
                              child: Stack(
                                fit: StackFit.expand,
                                children: [
                                  if (mode != 'BLUEPRINTS') _body(),
                                  if (_blueprintsOpened)
                                    Offstage(
                                      offstage: mode != 'BLUEPRINTS',
                                      child: TickerMode(
                                        enabled: mode == 'BLUEPRINTS',
                                        child: BlueprintFarmerScreen(
                                          key: ValueKey(
                                              'blueprint-farmer|${api.baseUrl}'),
                                          api: api,
                                          active: mode == 'BLUEPRINTS',
                                        ),
                                      ),
                                    ),
                                ],
                              ),
                            ),
                          ],
                        ),
                      ),
              ),
              _footer(),
            ],
          ),
        ),
      ),
    );
  }

  Widget _header() {
    final brand = Row(mainAxisSize: MainAxisSize.min, children: [
      const Icon(Icons.change_history, color: MongrelTheme.accent, size: 23),
      const SizedBox(width: 8),
      Text('MONGREL',
          style: MongrelTheme.monoStyle(
              size: 17,
              color: MongrelTheme.textPrimary,
              weight: FontWeight.w700,
              spacing: 2)),
      const SizedBox(width: 6),
      Text('// HUB',
          style: MongrelTheme.monoStyle(
              size: 13, color: MongrelTheme.accent, spacing: 1)),
    ]);
    final tabs = SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: Row(children: [
        for (final m in modes)
          Padding(
            padding: const EdgeInsets.only(right: 3),
            child: InkWell(
              onTap: () => _selectModeManually(m),
              child: AnimatedContainer(
                key: ValueKey('dashboard-tab-$m'),
                duration: const Duration(milliseconds: 150),
                padding:
                    const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
                decoration: BoxDecoration(
                  color: mode == m
                      ? MongrelTheme.accent.withValues(alpha: .12)
                      : _suggestedTab == m
                          ? MongrelTheme.statusWarn.withValues(alpha: .10)
                          : Colors.transparent,
                  border: Border(
                      bottom: BorderSide(
                          color: mode == m
                              ? MongrelTheme.accent
                              : _suggestedTab == m
                                  ? MongrelTheme.statusWarn
                                  : Colors.transparent,
                          width: 2)),
                ),
                child: Text(m,
                    style: MongrelTheme.monoStyle(
                        size: 11,
                        color: mode == m
                            ? MongrelTheme.accent
                            : _suggestedTab == m
                                ? MongrelTheme.statusWarn
                                : MongrelTheme.textSecondary,
                        weight: mode == m || _suggestedTab == m
                            ? FontWeight.w700
                            : FontWeight.w500)),
              ),
            ),
          ),
      ]),
    );
    final connection = Row(mainAxisSize: MainAxisSize.min, children: [
      ModeIndicator(key: ObjectKey(api), api: api, onMode: _onGameMode),
      const SizedBox(width: 4),
      Tooltip(
        message: 'Hub connection: ${api.baseUrl}',
        child: InkWell(
          key: const ValueKey('hub-connection-button'),
          borderRadius: BorderRadius.circular(4),
          onTap: _openHubConnection,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 8),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              Container(
                  width: 6,
                  height: 6,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: _telemetryLive
                        ? MongrelTheme.statusOk
                        : MongrelTheme.statusWarn,
                  )),
              const SizedBox(width: 6),
              Text(_telemetryLive ? 'LIVE' : 'OFFLINE',
                  style: MongrelTheme.monoStyle(
                      size: 10,
                      color: _telemetryLive
                          ? MongrelTheme.statusOk
                          : MongrelTheme.statusWarn)),
              const SizedBox(width: 4),
              const Icon(Icons.settings_ethernet,
                  size: 14, color: MongrelTheme.textSecondary),
            ]),
          ),
        ),
      ),
      IconButton(
        tooltip: 'Refresh',
        onPressed: _refresh,
        icon: const Icon(Icons.refresh,
            size: 18, color: MongrelTheme.textSecondary),
      ),
    ]);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 5),
      decoration: const BoxDecoration(
        color: Color(0xFF050D13),
        border: Border(bottom: BorderSide(color: MongrelTheme.panelBorder)),
      ),
      child: LayoutBuilder(builder: (context, c) {
        if (c.maxWidth >= 1000) {
          return Row(children: [
            brand,
            const SizedBox(width: 28),
            Expanded(child: tabs),
            connection,
          ]);
        }
        return Column(children: [
          Row(children: [
            Expanded(
                child: FittedBox(
                    fit: BoxFit.scaleDown,
                    alignment: Alignment.centerLeft,
                    child: brand)),
            connection
          ]),
          Align(alignment: Alignment.centerLeft, child: tabs),
        ]);
      }),
    );
  }

  Widget _footer() => Container(
        height: 25,
        padding: const EdgeInsets.symmetric(horizontal: 14),
        decoration: const BoxDecoration(
          border: Border(top: BorderSide(color: MongrelTheme.panelBorder)),
          color: Color(0xFF050D13),
        ),
        child: Row(children: [
          Expanded(
              child: Text(
            _telemetryLive
                ? 'TELEMETRY ${telemetry['source']?.toString().toUpperCase() ?? "LIVE"}  //  $mode'
                : 'WAITING FOR TELEMETRY  //  $mode',
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: MongrelTheme.monoStyle(size: 9, spacing: .5),
          )),
          Text('MONGREL HUB ${status['version'] ?? "—"}',
              style: MongrelTheme.monoStyle(size: 9, spacing: .5)),
        ]),
      );

  Widget _holo() {
    final shield = shieldValue(_ship);
    return CockpitPanel(
      key: const ValueKey('hologram'),
      title: 'Ship Hologram',
      status: !_telemetryLive
          ? 'OFFLINE'
          : shield != null && shield <= 0
              ? 'SHIELDS DOWN'
              : _ship['name'] == null
                  ? 'NO SHIP'
                  : 'TRACKING',
      statusColor: !_telemetryLive || (shield != null && shield <= 0)
          ? MongrelTheme.statusWarn
          : MongrelTheme.accent,
      padding: EdgeInsets.zero,
      child: ShipHologram3D(
        ship: _ship,
        live: _telemetryLive,
        api: api,
        active: mode == 'FLIGHT' || mode == 'MINING' || mode == 'FLEET',
      ),
    );
  }

  Widget _velocity() => CockpitPanel(
        title: 'Velocity',
        status: _ship['master_mode']?.toString() ?? '—',
        child: VelocityInstrument(ship: {
          ..._ship,
          'speed':
              _ship['speed'] ?? telemetry['velocity'] ?? telemetry['speed'],
        }),
      );

  Widget _navigation() => CockpitPanel(
        title: 'Navigation',
        status: 'IFCS',
        child: NavigationInstrument(ship: _ship),
      );

  Widget _systems() => CockpitPanel(
        title: 'Ship Systems',
        status: telemetryOn(_ship['power']) ? 'POWER ON' : 'STANDBY',
        statusColor: telemetryOn(_ship['power'])
            ? MongrelTheme.statusOk
            : MongrelTheme.textSecondary,
        child: ShipSystems(
            ship: _ship,
            countermeasures: telemetryMap(telemetry['countermeasures'])),
      );

  Widget _vitals() => CockpitPanel(
        title: 'Player Vitals',
        status: _telemetryLive ? 'BIOMETRICS' : 'OFFLINE',
        child: PlayerVitals(player: _player),
      );

  Widget _body() {
    return LayoutBuilder(builder: (context, c) {
      switch (mode) {
        case 'ON FOOT':
          return _columns(
              c,
              [
                _entry(_vitals(), 3, 390),
                _entry(_environment(), 2, 390),
                _entry(_inventoryPanel(), 2, 300),
                _entry(_currentShip(), 3, 300),
              ],
              columns: 2);
        case 'MINING':
          return _columns(
              c,
              [
                _entry(_holo(), 3, 500),
                _entry(_dataPanel('Mining Operations', '/api/mining/status'), 2,
                    245),
                _entry(_dataPanel('Mining Hold', '/api/mining/hold'), 2, 245),
                _entry(_dataPanel('Refinery', '/api/refinery/hold'), 2, 260),
                _entry(
                    _dataPanel('Blueprints', '/api/mining/blueprints'), 2, 260),
                _entry(_systems(), 2, 400),
                _entry(LookupPanel(key: ObjectKey(api), api: api), 2, 420),
              ],
              columns: 3);
        case 'FLEET':
          return _columns(
              c,
              [
                _entry(_holo(), 3, 520),
                _entry(_fleetPanel(), 2, 255),
                _entry(_orgFleetPanel(), 2, 255),
                _entry(_currentShip(), 2, 260),
                _entry(_systems(), 2, 400),
              ],
              columns: 3);
        case 'MAP':
          return _columns(
              c,
              [
                _entry(_mapPanel(), 3, 520),
                _entry(_navigation(), 2, 300),
                _entry(
                    _dataPanel('Live Members', '/api/live-map/live'), 2, 300),
                _entry(
                    _dataPanel('Map Locations', '/api/map/locations'), 2, 260),
                _entry(_dataPanel('Travel Lanes', '/api/map/lanes'), 2, 260),
              ],
              columns: 3);
        case 'ORG':
          return _columns(
              c,
              [
                _entry(GroupPanel(key: ObjectKey(api), api: api), 2, 400),
                _entry(_orgPanel(), 2, 360),
                _entry(_inventoryPanel(), 2, 360),
                _entry(_orgFleetPanel(), 2, 320),
                _entry(_dataPanel('Operations', '/api/org/ops'), 2, 320),
                _entry(_dataPanel('Members', '/api/org/members'), 2, 320),
                _entry(_hubPanel(), 2, 320),
              ],
              columns: 3);
        default:
          return _flight(c);
      }
    });
  }

  Widget _flight(BoxConstraints c) {
    const gap = 10.0;
    if (c.maxWidth >= 1050) {
      final height = math.max(c.maxHeight, 590.0);
      final content = SizedBox(
        height: height,
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Expanded(
              flex: 23,
              child: Column(children: [
                Expanded(flex: 52, child: _velocity()),
                const SizedBox(height: gap),
                Expanded(flex: 48, child: _navigation()),
              ]),
            ),
            const SizedBox(width: gap),
            Expanded(
              flex: 51,
              child: Column(children: [
                Expanded(flex: 62, child: _holo()),
                const SizedBox(height: gap),
                Expanded(flex: 38, child: _vitals()),
              ]),
            ),
            const SizedBox(width: gap),
            Expanded(
              flex: 26,
              child: Column(children: [
                Expanded(flex: 76, child: _systems()),
                const SizedBox(height: gap),
                Expanded(flex: 24, child: _fleetPanel(compact: true)),
              ]),
            ),
          ],
        ),
      );
      if (c.maxHeight >= 590) return content;
      return SingleChildScrollView(child: content);
    }
    if (c.maxWidth >= 650) {
      return SingleChildScrollView(
        child: Column(children: [
          SizedBox(height: 440, child: _holo()),
          const SizedBox(height: gap),
          _fixedRow([_velocity(), _navigation()], 340),
          const SizedBox(height: gap),
          _fixedRow([_systems(), _vitals()], 440),
          const SizedBox(height: gap),
          SizedBox(height: 180, child: _fleetPanel()),
        ]),
      );
    }
    return SingleChildScrollView(
      child: Column(children: [
        SizedBox(height: 410, child: _holo()),
        const SizedBox(height: gap),
        SizedBox(height: 320, child: _velocity()),
        const SizedBox(height: gap),
        SizedBox(height: 430, child: _systems()),
        const SizedBox(height: gap),
        SizedBox(height: 480, child: _vitals()),
        const SizedBox(height: gap),
        SizedBox(height: 320, child: _navigation()),
        const SizedBox(height: gap),
        SizedBox(height: 180, child: _fleetPanel()),
      ]),
    );
  }

  Widget _fixedRow(List<Widget> children, double height) => SizedBox(
        height: height,
        child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          for (var i = 0; i < children.length; i++) ...[
            if (i > 0) const SizedBox(width: 10),
            Expanded(child: children[i]),
          ],
        ]),
      );

  _PanelEntry _entry(Widget child, int flex, double height) =>
      _PanelEntry(child, flex, height);

  Widget _columns(BoxConstraints c, List<_PanelEntry> entries,
      {required int columns}) {
    final count = c.maxWidth >= 1050
        ? columns
        : c.maxWidth >= 650
            ? 2
            : 1;
    if (count == 1) {
      return ListView.separated(
        itemCount: entries.length,
        separatorBuilder: (_, __) => const SizedBox(height: 10),
        itemBuilder: (_, i) =>
            SizedBox(height: entries[i].height, child: entries[i].child),
      );
    }
    final cols = List.generate(count, (_) => <_PanelEntry>[]);
    final heights = List.filled(count, 0.0);
    for (final e in entries) {
      var target = 0;
      for (var i = 1; i < count; i++) {
        if (heights[i] < heights[target]) target = i;
      }
      cols[target].add(e);
      heights[target] += e.height;
    }
    // Put the primary view in the center on three-column layouts.
    if (count == 3 && entries.isNotEmpty && entries.first.flex == 3) {
      final first = cols[0];
      cols[0] = cols[1];
      cols[1] = first;
    }
    return SingleChildScrollView(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          for (var i = 0; i < count; i++) ...[
            if (i > 0) const SizedBox(width: 10),
            Expanded(
              flex: count == 3 && i == 1 && entries.first.flex == 3 ? 3 : 2,
              child: Column(children: [
                for (var j = 0; j < cols[i].length; j++) ...[
                  if (j > 0) const SizedBox(height: 10),
                  SizedBox(height: cols[i][j].height, child: cols[i][j].child),
                ],
              ]),
            ),
          ],
        ],
      ),
    );
  }

  Widget _message(String title, String detail,
          {IconData icon = Icons.inbox_outlined}) =>
      Center(
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Icon(icon, size: 24, color: MongrelTheme.accentDim),
            const SizedBox(height: 8),
            Text(title,
                textAlign: TextAlign.center,
                style: MongrelTheme.monoStyle(
                    size: 11, color: MongrelTheme.textPrimary)),
            if (detail.isNotEmpty) ...[
              const SizedBox(height: 5),
              Text(detail,
                  textAlign: TextAlign.center,
                  style: const TextStyle(
                      fontSize: 11, color: MongrelTheme.textSecondary)),
            ],
          ]),
        ),
      );

  List<MapEntry<String, String>> _fleetItems() {
    final out = <MapEntry<String, String>>[];
    void addShip(dynamic s, String owner) {
      if (s is Map) {
        final name = s['name'] ?? s['ship'] ?? s['title'] ?? 'Unknown ship';
        final count = s['count'] ?? s['quantity'];
        out.add(MapEntry(name.toString().replaceAll('_', ' '),
            count != null ? '×$count' : owner));
      } else if (s != null) {
        out.add(MapEntry(s.toString().replaceAll('_', ' '), owner));
      }
    }

    final hangars = fleet['hangars'];
    if (hangars is List) {
      for (final h in hangars) {
        if (h is Map) {
          final owner = h['owner']?.toString() ?? '';
          final ships = h['ships'];
          if (ships is List) {
            for (final s in ships) {
              addShip(s, owner);
            }
          } else if (ships is Map) {
            ships.forEach(
                (k, v) => out.add(MapEntry(k.toString(), v.toString())));
          }
        }
      }
    }
    if (fleet['ships'] is List) {
      for (final s in fleet['ships'] as List) {
        addShip(s, '');
      }
    }
    return out;
  }

  Widget _entries(List<MapEntry<String, String>> entries) => ListView.separated(
        padding: EdgeInsets.zero,
        itemCount: entries.length,
        separatorBuilder: (_, __) =>
            const Divider(height: 1, color: MongrelTheme.panelBorder),
        itemBuilder: (_, i) => HudValue(entries[i].key, entries[i].value),
      );

  Widget _fleetPanel({bool compact = false}) {
    final items = _fleetItems();
    return CockpitPanel(
      title: 'Personal Fleet',
      status: fleet['error'] != null ? 'UNAVAILABLE' : '${items.length} SHIPS',
      child: items.isNotEmpty
          ? _entries(items)
          : compact
              ? Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                        fleet['error'] != null
                            ? 'Fleet unavailable'
                            : 'No shared hangar ships',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: MongrelTheme.monoStyle(size: 10)),
                    const SizedBox(height: 6),
                    HudValue('Current',
                        ShipIdentity.parse(_ship['name']?.toString()).name,
                        color: MongrelTheme.accent),
                  ],
                )
              : _message(
                  fleet['error'] != null
                      ? 'FLEET UNAVAILABLE'
                      : 'NO SHARED SHIPS',
                  fleet['error'] != null
                      ? 'Could not load the personal fleet.'
                      : 'Shared personal hangars will appear here.',
                  icon: Icons.rocket_outlined),
    );
  }

  Widget _orgFleetPanel() {
    final f = orgFleet['fleet'];
    final entries = <MapEntry<String, String>>[];
    if (f is Map) {
      f.forEach((k, v) =>
          entries.add(MapEntry(k.toString().replaceAll('_', ' '), '×$v')));
    } else if (f is List) {
      for (final item in f) {
        entries.add(MapEntry(
            item is Map
                ? (item['ship'] ?? item['name'] ?? 'Ship').toString()
                : item.toString(),
            item is Map ? (item['count'] ?? '').toString() : ''));
      }
    }
    return CockpitPanel(
      title: 'Organization Fleet',
      status: '${entries.length} TYPES',
      child: entries.isEmpty
          ? _message(
              orgFleet['error'] != null
                  ? 'FLEET UNAVAILABLE'
                  : 'NO ORGANIZATION SHIPS',
              'Organization fleet totals will appear here.')
          : _entries(entries),
    );
  }

  Widget _inventoryPanel() {
    final err = inventory['error'];
    final raw =
        inventory['items'] ?? inventory['inventory'] ?? inventory['entries'];
    final entries = <MapEntry<String, String>>[];
    if (raw is List) {
      for (final item in raw) {
        if (item is Map) {
          entries.add(MapEntry(
              (item['name'] ?? item['item'] ?? 'Item').toString(),
              (item['quantity'] ?? item['count'] ?? '').toString()));
        } else {
          entries.add(MapEntry(item.toString(), ''));
        }
      }
    } else if (raw is Map) {
      raw.forEach((k, v) => entries.add(MapEntry(k.toString(), _display(v))));
    }
    return CockpitPanel(
      title: 'Organization Inventory',
      status: err == 401 || err == 403
          ? 'LOGIN REQUIRED'
          : err != null
              ? 'UNAVAILABLE'
              : '${entries.length} ITEMS',
      statusColor: err != null ? MongrelTheme.statusWarn : MongrelTheme.accent,
      child: err == 401 || err == 403
          ? _message(
              'SIGN IN REQUIRED',
              'Organization inventory is shared after signing in to Mongrel Hub.'
                  '${inventoryStatus['entries'] != null ? "\nShared entries: ${inventoryStatus['entries']}" : ""}',
              icon: Icons.lock_outline)
          : entries.isEmpty
              ? _message(
                  err != null ? 'INVENTORY UNAVAILABLE' : 'INVENTORY EMPTY',
                  err != null
                      ? 'Could not load organization inventory.'
                      : 'No shared items.')
              : _entries(entries),
    );
  }

  Widget _currentShip() {
    final id = ShipIdentity.parse(_ship['name']?.toString());
    return CockpitPanel(
      title: 'Current Ship',
      status: _telemetryLive ? 'LIVE' : 'OFFLINE',
      child: SingleChildScrollView(
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(id.name,
              style: const TextStyle(
                  fontSize: 24,
                  color: MongrelTheme.textPrimary,
                  fontWeight: FontWeight.w300,
                  letterSpacing: 1.5)),
          const SizedBox(height: 5),
          Text(id.manufacturer,
              style:
                  MongrelTheme.monoStyle(size: 10, color: MongrelTheme.accent)),
          const SizedBox(height: 14),
          HudValue(
              'Location state',
              telemetryOn(_ship['landed'])
                  ? 'LANDED'
                  : _ship.isEmpty
                      ? '—'
                      : 'IN FLIGHT'),
          HudValue(
              'Seat', _ship['seat']?.toString().replaceAll('_', ' ') ?? '—'),
          HudValue('Master mode', _ship['master_mode']?.toString() ?? '—'),
          HudValue('Heading', telemetryText(_ship['heading'], suffix: '°')),
          HudValue('Hull', telemetryText(_ship['hull'], suffix: '%')),
        ]),
      ),
    );
  }

  Widget _environment() => CockpitPanel(
        title: 'Environment & Suit',
        status: 'EVA',
        child: SingleChildScrollView(
          child: Column(children: [
            const SizedBox(height: 12),
            const Icon(Icons.accessibility_new,
                size: 100, color: MongrelTheme.accent),
            const SizedBox(height: 20),
            HudValue(
                'External temperature',
                telemetryText(_player['external_temperature'],
                    digits: 1, suffix: '°C')),
            HudValue('Body temperature',
                telemetryText(_player['temperature'], digits: 1, suffix: '°C')),
            HudValue('Gravity',
                telemetryText(_player['gravity'], digits: 2, suffix: ' G')),
            HudValue(
                'Radiation', telemetryText(_player['radiation'], digits: 2)),
            HudValue('Oxygen', telemetryText(_player['oxygen'], suffix: '%')),
            HudValue('Heart rate',
                telemetryText(_player['heart_rate'], suffix: ' BPM')),
          ]),
        ),
      );

  String _display(dynamic v) {
    if (v == null) return '—';
    if (v is bool) return v ? 'YES' : 'NO';
    if (v is num) {
      return telemetryText(v,
          digits: v is int || v == v.roundToDouble() ? 0 : 1);
    }
    if (v is List) {
      return v.isEmpty
          ? 'NONE'
          : v.map((e) => e is Map || e is List ? '…' : e.toString()).join(', ');
    }
    if (v is Map) {
      final name = v['name'] ?? v['title'] ?? v['item'] ?? v['ship'] ?? v['id'];
      if (name != null) return name.toString();
      return v.entries
          .take(3)
          .map((e) =>
              '${e.key}: ${e.value is Map || e.value is List ? "…" : e.value}')
          .join(' · ');
    }
    return v.toString();
  }

  Widget _dataPanel(String title, String path) {
    final data = extra[path];
    final err = data?['error'];
    Widget child;
    if (data == null) {
      child = const Center(child: CircularProgressIndicator(strokeWidth: 2));
    } else if (err != null) {
      child = _message(
          err == 401 || err == 403 ? 'SIGN IN REQUIRED' : 'UNAVAILABLE',
          err == 401 && (path == '/api/org/ops' || path == '/api/ops/ops' || path == '/api/ops/ranks')
              ? 'Log in with Discord to see this'
          : err == 401 || err == 403
              ? 'Sign in to Mongrel Hub to view this information.'
              : 'Could not load this information.',
          icon: err == 401 || err == 403
              ? Icons.lock_outline
              : Icons.info_outline);
    } else {
      final rows = <Widget>[];
      for (final e in data.entries) {
        if (e.key == 'error') continue;
        final label = e.key.replaceAll('_', ' ');
        if (e.key == 'note') {
          rows.add(Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(e.value.toString(),
                style: const TextStyle(
                    fontSize: 11, color: MongrelTheme.textSecondary)),
          ));
        } else if (e.value is List && (e.value as List).isNotEmpty) {
          rows.add(Padding(
            padding: const EdgeInsets.only(top: 5, bottom: 3),
            child: Text(label.toUpperCase(),
                style: MongrelTheme.monoStyle(
                    size: 10, color: MongrelTheme.accent)),
          ));
          for (final item in (e.value as List).take(50)) {
            if (item is Map) {
              final name = item['name'] ??
                  item['title'] ??
                  item['item'] ??
                  item['id'] ??
                  'Entry';
              final detail = item['ship'] ??
                  item['quantity'] ??
                  item['count'] ??
                  item['status'] ??
                  item['system'];
              rows.add(HudValue(name.toString(), _display(detail)));
            } else {
              rows.add(Padding(
                padding: const EdgeInsets.symmetric(vertical: 4),
                child: Text(item.toString(),
                    style: MongrelTheme.monoStyle(
                        size: 11, color: MongrelTheme.textPrimary, spacing: 0)),
              ));
            }
          }
        } else {
          rows.add(HudValue(label, _display(e.value)));
        }
      }
      child = rows.isEmpty
          ? _message('NO DATA', '')
          : SingleChildScrollView(
              child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: rows));
    }
    return CockpitPanel(title: title, child: child);
  }

  Widget _mapPanel() {
    final live = extra['/api/live-map/live'] ?? const <String, dynamic>{};
    final members =
        live['members'] is List ? live['members'] as List : const [];
    final jumpPath = live['jump_path'] is Map
        ? Map<String, dynamic>.from(live['jump_path'] as Map)
        : null;
    final hasJumpPath = _TacticalMapPainter.hasValidJumpPath(jumpPath);
    final jpLabel =
        (jumpPath?['name'] ?? jumpPath?['note'] ?? 'NEAREST SNARE').toString();
    final jpDist = telemetryNumber(jumpPath?['distance']);
    return CockpitPanel(
      title: 'Tactical Map',
      status: live['source']?.toString() ?? 'LOCAL',
      padding: EdgeInsets.zero,
      child: Stack(children: [
        Positioned.fill(
            child: CustomPaint(
                painter: _TacticalMapPainter(
                    members, telemetryNumber(_ship['heading']) ?? 0,
                    jumpPath: jumpPath))),
        if (hasJumpPath)
          Positioned(
            left: 10,
            top: 10,
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
              decoration: BoxDecoration(
                color: const Color(0xE00A0F1A),
                border: Border.all(
                    color: const Color(0xFF38BDF8).withValues(alpha: .6)),
                borderRadius: BorderRadius.circular(4),
              ),
              child: Row(mainAxisSize: MainAxisSize.min, children: [
                Container(
                    width: 12,
                    height: 2,
                    color: const Color(0xFF38BDF8),
                    margin: const EdgeInsets.only(right: 5)),
                const Text('◆ ',
                    style: TextStyle(
                        color: Color(0xFFEF4444),
                        fontSize: 10,
                        fontWeight: FontWeight.bold)),
                Text(
                  jpDist != null
                      ? 'JUMP: $jpLabel (${jpDist.round()} km)'
                      : 'JUMP: $jpLabel',
                  style: MongrelTheme.monoStyle(
                      size: 9, color: MongrelTheme.textPrimary),
                ),
              ]),
            ),
          ),
        Positioned(
          left: 12,
          right: 12,
          bottom: 12,
          child: Text(
            members.any((m) =>
                    m is Map &&
                    telemetryNumber(m['x']) != null &&
                    telemetryNumber(m['z'] ?? m['y']) != null)
                ? 'LIVE MEMBER POSITIONS'
                : 'LOCAL HEADING  //  NO POSITION COORDINATES REPORTED',
            textAlign: TextAlign.center,
            style: MongrelTheme.monoStyle(
                size: 9, color: MongrelTheme.textSecondary),
          ),
        ),
      ]),
    );
  }

  Widget _orgPanel() => CockpitPanel(
        title: 'Organization',
        status: org['error'] == null ? 'CONNECTED' : 'OFFLINE',
        child: SingleChildScrollView(
          child:
              Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            const Text('MONGREL HORDE',
                style: TextStyle(
                    fontSize: 23,
                    color: MongrelTheme.textPrimary,
                    letterSpacing: 1.5,
                    fontWeight: FontWeight.w300)),
            const SizedBox(height: 16),
            HudValue('Authentication',
                org['auth_configured'] == true ? 'CONFIGURED' : '—'),
            HudValue('Security', org['secure'] == true ? 'ENABLED' : '—'),
            HudValue('Organization fleet', _display(orgFleet['items'])),
            HudValue('Shared inventory', _display(inventoryStatus['entries'])),
            const SizedBox(height: 12),
            if (org['role_system'] != null)
              Text(org['role_system'].toString(),
                  style: const TextStyle(
                      color: MongrelTheme.textSecondary, fontSize: 12)),
          ]),
        ),
      );

  Widget _hubPanel() => CockpitPanel(
        title: 'Hub Status',
        status: status['error'] == null ? 'CONNECTED' : 'OFFLINE',
        child: SingleChildScrollView(
          child: Column(children: [
            HudValue('Version', _display(status['version'])),
            HudValue('Platform', _display(status['platform'])),
            HudValue('Telemetry', _telemetryLive ? 'LIVE' : 'OFFLINE'),
            HudValue('Source', _display(telemetry['source'])),
            const SizedBox(height: 10),
            Wrap(spacing: 5, runSpacing: 5, children: [
              if (status['modules'] is List)
                for (final m in status['modules'] as List)
                  HudPill(m.toString()),
            ]),
          ]),
        ),
      );
}

class _PanelEntry {
  final Widget child;
  final int flex;
  final double height;
  const _PanelEntry(this.child, this.flex, this.height);
}

class _TacticalMapPainter extends CustomPainter {
  final List<dynamic> members;
  final double heading;
  final Map<String, dynamic>? jumpPath;
  _TacticalMapPainter(this.members, this.heading, {this.jumpPath});

  static Offset? _extractPoint(dynamic raw) {
    if (raw is! Map) return null;
    final x = telemetryNumber(raw['x']);
    final y = telemetryNumber(raw['z'] ?? raw['y']);
    if (x == null || y == null) return null;
    return Offset(x, y);
  }

  static bool hasValidJumpPath(Map<String, dynamic>? jp) {
    if (jp == null) return false;
    return _extractPoint(jp['from']) != null && _extractPoint(jp['to']) != null;
  }

  @override
  void paint(Canvas canvas, Size size) {
    final c = size.center(Offset.zero);
    final r = math.max(10.0, math.min(size.width, size.height) / 2 - 35);
    final p = Paint()
      ..color = MongrelTheme.accent.withValues(alpha: .2)
      ..style = PaintingStyle.stroke;
    for (var i = 1; i <= 4; i++) {
      canvas.drawCircle(c, r * i / 4, p);
    }
    canvas.drawLine(c - Offset(r, 0), c + Offset(r, 0), p);
    canvas.drawLine(c - Offset(0, r), c + Offset(0, r), p);
    for (var i = 0; i < 36; i++) {
      final a = i * math.pi / 18;
      final d = Offset(math.sin(a), -math.cos(a));
      canvas.drawLine(c + d * (r - (i % 3 == 0 ? 10 : 4)), c + d * r, p);
    }
    final points = <Offset>[];
    for (final m in members) {
      final pt = _extractPoint(m);
      if (pt != null) points.add(pt);
    }
    final jpFrom = jumpPath != null ? _extractPoint(jumpPath!['from']) : null;
    final jpTo = jumpPath != null ? _extractPoint(jumpPath!['to']) : null;
    var extent = 1.0;
    for (final pt in points) {
      extent = math.max(extent, math.max(pt.dx.abs(), pt.dy.abs()));
    }
    if (jpFrom != null && jpTo != null) {
      extent = math.max(extent, math.max(jpFrom.dx.abs(), jpFrom.dy.abs()));
      extent = math.max(extent, math.max(jpTo.dx.abs(), jpTo.dy.abs()));
    }
    final scale = r * .85 / extent;
    for (final pt in points) {
      canvas.drawCircle(
          c + pt * scale, 4, Paint()..color = MongrelTheme.statusWarn);
    }
    if (jpFrom != null && jpTo != null) {
      final start = c + jpFrom * scale;
      final end = c + jpTo * scale;
      final routePaint = Paint()
        ..color = const Color(0xFF38BDF8)
        ..strokeWidth = 2.0
        ..style = PaintingStyle.stroke;
      final delta = end - start;
      final dist = delta.distance;
      if (dist > 0) {
        final dir = delta / dist;
        const dash = 6.0;
        const gap = 4.0;
        var walked = 0.0;
        while (walked < dist) {
          final segEnd = math.min(walked + dash, dist);
          canvas.drawLine(start + dir * walked, start + dir * segEnd, routePaint);
          walked += dash + gap;
        }
      }
      // Nearest-snare marker: outer ring + red diamond
      canvas.drawCircle(
          end,
          9,
          Paint()
            ..color = const Color(0xFFEF4444).withValues(alpha: .85)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 1.5);
      final diamond = Path()
        ..moveTo(end.dx, end.dy - 6)
        ..lineTo(end.dx + 6, end.dy)
        ..lineTo(end.dx, end.dy + 6)
        ..lineTo(end.dx - 6, end.dy)
        ..close();
      canvas.drawPath(diamond, Paint()..color = const Color(0xFFEF4444));
    }
    canvas.save();
    canvas.translate(c.dx, c.dy);
    canvas.rotate(heading * math.pi / 180);
    canvas.drawPath(
        Path()
          ..moveTo(0, -13)
          ..lineTo(9, 10)
          ..lineTo(0, 5)
          ..lineTo(-9, 10)
          ..close(),
        Paint()..color = MongrelTheme.accent);
    canvas.restore();
    final tp = TextPainter(
      text: TextSpan(
          text: 'N',
          style: MongrelTheme.monoStyle(size: 12, color: MongrelTheme.accent)),
      textDirection: TextDirection.ltr,
    )..layout();
    tp.paint(canvas, c + Offset(-tp.width / 2, -r - 20));
  }

  @override
  bool shouldRepaint(covariant _TacticalMapPainter oldDelegate) => true;
}
