import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'package:flutter/foundation.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../models/ship_meshes.dart';
import '../services/hub_api.dart';
import 'ship_damage.dart';
import '../theme/mongrel_theme.dart';
import 'cockpit_panel.dart';
import 'ship_catalog_picker.dart';

@visibleForTesting
int hologramAnimationFrames = 0;

class ShipMeshLoader {
  static Future<Map<String, dynamic>>? _manifest;
  static final Map<String, ShipMesh> _cache = {};

  static Future<Map<String, dynamic>> _loadManifest() async {
    try {
      final s = await rootBundle.loadString('assets/ships/manifest.json');
      return telemetryMap((jsonDecode(s) as Map)['models']);
    } catch (_) {
      return {};
    }
  }

  static ShipMesh _remember(String key, ShipMesh mesh) {
    _cache.remove(key);
    _cache[key] = mesh;
    trimMeshCache(_cache);
    return mesh;
  }

  static ShipMesh _parse(String path, String source, ShipMesh fallback) =>
      path.toLowerCase().endsWith('.obj')
          ? ShipMeshes.parseObj(source, fallback)
          : ShipMeshes.parseJson(source, fallback);

  static Future<ShipMesh> load(String? name) async {
    final id = ShipIdentity.parse(name);
    final fallback = ShipMeshes.forShip(name);
    // No ship (on foot): nothing to look up, so skip disk and asset lookups.
    if (id.key.isEmpty) return fallback;
    final cached = _cache.remove(id.key);
    if (cached != null) {
      _cache[id.key] = cached;
      return cached;
    }
    final keys = <String>[id.key, id.kind];
    if (!kIsWeb &&
        (Platform.isLinux || Platform.isWindows || Platform.isMacOS)) {
      final home =
          Platform.environment['HOME'] ?? Platform.environment['USERPROFILE'];
      if (home != null) {
        for (final key in keys) {
          if (key.isEmpty) continue;
          for (final ext in ['obj', 'json']) {
            try {
              final file =
                  File('$home/.local/share/mongrel-hub/ships/$key.$ext');
              if (await file.exists() &&
                  await file.length() <= 8 * 1024 * 1024) {
                final mesh =
                    _parse(file.path, await file.readAsString(), fallback);
                return _remember(id.key, mesh);
              }
            } catch (_) {
              // Invalid local models fall through to bundled or procedural meshes.
            }
          }
        }
      }
    }
    final manifest = await (_manifest ??= _loadManifest());
    for (final key in keys) {
      final path = manifest[key];
      if (path is String && path.startsWith('assets/')) {
        try {
          final mesh =
              _parse(path, await rootBundle.loadString(path), fallback);
          return _remember(id.key, mesh);
        } catch (_) {
          // Keep the procedural model if an asset cannot be loaded.
        }
      }
    }
    return _remember(id.key, fallback);
  }
}

/// Keep the most recently used meshes within a fixed memory budget.
void trimMeshCache(Map<String, ShipMesh> cache) {
  int cost() => cache.values
      .fold<int>(0, (sum, m) => sum + m.faces.length + m.vertices.length);
  while (cache.length > 1 && (cache.length > 12 || cost() > 60000)) {
    cache.remove(cache.keys.first);
  }
}

class ShipHologram3D extends StatefulWidget {
  final Map<String, dynamic> ship;
  final bool live;
  final HubApi? api;
  final DamagePreview initialDamagePreview;
  final bool active;
  const ShipHologram3D({
    super.key,
    required this.ship,
    this.live = true,
    this.api,
    this.initialDamagePreview = DamagePreview.live,
    this.active = true,
  });

  @override
  State<ShipHologram3D> createState() => _ShipHologram3DState();
}

class _ShipHologram3DState extends State<ShipHologram3D>
    with WidgetsBindingObserver {
  static const frameInterval = Duration(microseconds: 41667); // 24 FPS
  static const double _defaultYaw = -.72;
  static const double _defaultPitch = .43;
  Timer? _animationTimer;
  bool _foreground = true;
  bool _tickerEnabled = true;
  final ValueNotifier<int> _frame = ValueNotifier<int>(0);
  final Stopwatch _clock = Stopwatch()..start();
  Duration _last = Duration.zero;
  double _time = 0;
  double _yaw = _defaultYaw;
  double _pitch = _defaultPitch;
  double _zoom = 1;
  double _startZoom = 1;
  double _bank = 0;
  double _targetBank = 0;
  bool _auto = true;
  bool _dragging = false;
  bool _shields = true;
  bool _wireOnly = false;
  String? _preview;
  String? _previewLabel;
  String? _previewManufacturer;
  int? _catalogCount;
  late ShipMesh _mesh;
  int _loadToken = 0;
  Timer? _retryTimer;
  String _modelStatus = '';
  bool _showDamage = true;
  DamagePreview _damagePreview = DamagePreview.live;
  static final Map<String, ShipMesh> _remoteCache = {};

  static String? _nameOf(Map<String, dynamic> ship) {
    for (final key in ['class_name', 'name', 'display_name']) {
      final n = ship[key]?.toString().trim();
      if (n != null && n.isNotEmpty) return n;
    }
    return null;
  }

  String? get _shipName => _preview ?? _nameOf(widget.ship);

  bool get _simulated => _damagePreview != DamagePreview.live;

  Map<String, dynamic> get _displayShip =>
      damagePreviewShip(widget.ship, _damagePreview);

  @override
  void initState() {
    super.initState();
    _damagePreview = widget.initialDamagePreview;
    _mesh = ShipMeshes.forShip(_shipName);
    WidgetsBinding.instance.addObserver(this);
    unawaited(_loadCatalogCount());
    _foreground = _isForeground(WidgetsBinding.instance.lifecycleState);
    unawaited(_load());
  }

  Future<void> _loadCatalogCount() async {
    final api = widget.api;
    if (api == null) return;
    final catalog = await HologramCatalogCache.load(api);
    if (!mounted || catalog.fallback) return;
    setState(() => _catalogCount = catalog.ships.length);
  }

  Future<void> _openCatalog() async {
    final pick = await showHologramCatalogPicker(context,
        api: widget.api, current: _preview);
    if (!mounted || pick == null) return;
    setState(() {
      _preview = pick.key.isEmpty ? null : pick.key;
      _previewLabel = _preview == null ? null : pick.ship?.displayName;
      _previewManufacturer =
          _preview == null ? null : pick.ship?.manufacturer;
    });
    _changeShip();
    unawaited(_loadCatalogCount());
  }

  static bool _isForeground(AppLifecycleState? state) =>
      state == null ||
      state == AppLifecycleState.resumed ||
      // A visible desktop companion window loses focus while the user plays.
      // Keep its capped animation running so damage remains visible in-game.
      (state == AppLifecycleState.inactive &&
          !kIsWeb &&
          (Platform.isLinux || Platform.isWindows || Platform.isMacOS));

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _tickerEnabled = TickerMode.valuesOf(context).enabled;
    _syncAnimation();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _foreground = _isForeground(state);
    _syncAnimation();
  }

  void _syncAnimation() {
    final run = mounted && _foreground && _tickerEnabled && widget.active;
    if (run) {
      if (_animationTimer == null) {
        _last = _clock.elapsed;
        _animationTimer = Timer.periodic(frameInterval, (_) => _tick());
      }
    } else {
      _animationTimer?.cancel();
      _animationTimer = null;
    }
  }

  bool _isOnScreen() {
    final object = context.findRenderObject();
    if (object is! RenderBox || !object.attached || !object.hasSize) {
      return true;
    }
    final rect = object.localToGlobal(Offset.zero) & object.size;
    final view = View.maybeOf(context);
    if (view != null) {
      final screen = Offset.zero & (view.physicalSize / view.devicePixelRatio);
      if (!rect.overlaps(screen)) return false;
    }
    BuildContext? current = context;
    while (current != null) {
      final scrollable = Scrollable.maybeOf(current);
      if (scrollable == null) break;
      final viewport = scrollable.context.findRenderObject();
      if (viewport is RenderBox && viewport.attached && viewport.hasSize) {
        final bounds = viewport.localToGlobal(Offset.zero) & viewport.size;
        if (!rect.overlaps(bounds)) return false;
      }
      current = scrollable.context;
    }
    return true;
  }

  void _tick() {
    if (!mounted) return;
    final now = _clock.elapsed;
    var dt = (now - _last).inMicroseconds / 1000000;
    _last = now;
    if (!_isOnScreen()) return;
    dt = dt.clamp(0.0, .1);
    _time += dt;
    if (_auto && !_dragging) _yaw = (_yaw + dt * .16) % (2 * math.pi);
    _bank += (_targetBank - _bank) * math.min(1, dt * 3);
    _targetBank *= math.max(0, 1 - dt * .8);
    hologramAnimationFrames++;
    _frame.value++;
  }

  @override
  void didUpdateWidget(covariant ShipHologram3D oldWidget) {
    super.didUpdateWidget(oldWidget);
    _syncAnimation();
    if ((_nameOf(oldWidget.ship) != _nameOf(widget.ship) && _preview == null) ||
        oldWidget.api?.baseUrl != widget.api?.baseUrl) {
      _changeShip();
      unawaited(_loadCatalogCount());
    }
    if (oldWidget.initialDamagePreview != widget.initialDamagePreview) {
      _damagePreview = widget.initialDamagePreview;
    }
    final a = telemetryNumber(oldWidget.ship['heading']);
    final b = telemetryNumber(widget.ship['heading']);
    if (a != null && b != null) {
      final delta = ((b - a + 540) % 360) - 180;
      _targetBank = (-delta * .025).clamp(-.28, .28);
    }
  }

  void _changeShip() {
    _mesh = ShipMeshes.forShip(_shipName);
    unawaited(_load());
  }

  bool _localImported = false;

  Future<void> _load() async {
    final token = ++_loadToken;
    _retryTimer?.cancel();
    final name = _shipName;
    _modelStatus = '';
    _localImported = false;
    final api = widget.api;
    // Ask the hub for its cached Fleetyards mesh right away instead of waiting
    // for the local/bundled lookup, so a slow disk or asset read can never
    // keep the hologram stuck on the procedural fallback.
    if (api != null && name != null && name.isNotEmpty) {
      final cacheKey = '${api.baseUrl}|$name';
      final cached = _remoteCache.remove(cacheKey);
      if (cached != null) {
        _remoteCache[cacheKey] = cached;
        setState(() => _mesh = cached);
      } else {
        setState(() => _modelStatus = 'LOADING MODEL');
        unawaited(_fetchRemote(api, name, cacheKey, token, 0));
      }
    }
    ShipMesh mesh;
    try {
      mesh = await ShipMeshLoader.load(name);
    } catch (_) {
      mesh = ShipMeshes.forShip(name);
    }
    if (!mounted || token != _loadToken) return;
    if (mesh.imported) {
      // A user supplied local model keeps priority over the hub mesh.
      _localImported = true;
      setState(() {
        _mesh = mesh;
        _modelStatus = '';
      });
      return;
    }
    // Keep a hub mesh that already arrived instead of the procedural one.
    if (_mesh.imported) return;
    setState(() => _mesh = mesh);
  }

  Future<void> _fetchRemote(
      HubApi api, String name, String cacheKey, int token, int attempt) async {
    Map<String, dynamic> data;
    try {
      data = await api.hologramMesh(name);
    } catch (e) {
      data = {'status': 'unavailable', 'error': e.toString()};
    }
    if (!mounted || token != _loadToken || _localImported) return;
    _retryTimer?.cancel();
    _retryTimer = null;
    if (data['status'] == 'pending') {
      if (attempt < 120) {
        _retryTimer = Timer(const Duration(seconds: 1), () {
          unawaited(_fetchRemote(api, name, cacheKey, token, attempt + 1));
        });
        return;
      }
    } else if (data['vertices'] is List && data['faces'] is List) {
      try {
        final mesh =
            ShipMeshes.parseJson(jsonEncode(data), ShipMeshes.forShip(name));
        _remoteCache.remove(cacheKey);
        _remoteCache[cacheKey] = mesh;
        trimMeshCache(_remoteCache);
        setState(() {
          _mesh = mesh;
          _modelStatus = '';
        });
        return;
      } catch (_) {
        // Keep the procedural hologram if the returned mesh is invalid.
      }
    }
    setState(() => _modelStatus = 'FALLBACK MODEL');
    // Retry later in case the hub was starting or the network was unavailable.
    final transient = data['transient'] == true;
    _retryTimer = Timer(Duration(seconds: transient ? 10 : 125), () {
      if (mounted && token == _loadToken) {
        unawaited(_fetchRemote(api, name, cacheKey, token, 0));
      }
    });
  }

  void _setZoom(double z) {
    if (!mounted || !z.isFinite) return;
    setState(() => _zoom = z.clamp(.55, 2.2));
  }

  void _reset() {
    setState(() {
      _yaw = _defaultYaw;
      _pitch = _defaultPitch;
      _zoom = 1;
      _bank = 0;
      _targetBank = 0;
      _auto = true;
    });
  }

  @override
  void dispose() {
    _loadToken++;
    WidgetsBinding.instance.removeObserver(this);
    _retryTimer?.cancel();
    _retryTimer = null;
    _animationTimer?.cancel();
    _animationTimer = null;
    _clock.stop();
    _frame.dispose();
    super.dispose();
  }

  Widget _button(IconData icon, String tooltip, VoidCallback action,
      {bool active = false}) {
    return Tooltip(
      message: tooltip,
      child: InkWell(
        onTap: action,
        child: Container(
          width: 30,
          height: 28,
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: active
                ? MongrelTheme.accent.withValues(alpha: .12)
                : Colors.transparent,
            border: Border.all(
                color: active
                    ? MongrelTheme.accent.withValues(alpha: .45)
                    : MongrelTheme.panelBorder),
          ),
          child: Icon(icon,
              size: 16,
              color: active ? MongrelTheme.accent : MongrelTheme.textSecondary),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final id = ShipIdentity.parse(_shipName);
    final ship = _displayShip;
    final damage = ShipDamage.fromShip(ship);
    final hull = damage.hull;
    final live = widget.live || _simulated;
    final color = live
        ? (hull == null ? MongrelTheme.accent : hullDamageColor(hull))
        : MongrelTheme.textSecondary;
    final shield = shieldValue(ship);
    final gear = telemetryOn(ship['gear']);
    final landed = telemetryOn(ship['landed']);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 10, 12, 0),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                        _preview != null && (_previewLabel ?? '').isNotEmpty
                            ? _previewLabel!.toUpperCase()
                            : id.name,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                            color: MongrelTheme.textPrimary,
                            fontSize: 25,
                            fontWeight: FontWeight.w300,
                            letterSpacing: 1.8,
                            height: 1.1)),
                    const SizedBox(height: 4),
                    Text(
                        '/// ${_preview != null && (_previewManufacturer ?? '').isNotEmpty ? _previewManufacturer!.toUpperCase() : id.manufacturer}  ·  ${_mesh.category}',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: MongrelTheme.monoStyle(
                            size: 9, color: color, spacing: .5)),
                  ],
                ),
              ),
              const SizedBox(width: 8),
              PopupMenuButton<String>(
                tooltip: 'Preview ship models',
                color: MongrelTheme.panel,
                onOpened: () => unawaited(_loadCatalogCount()),
                onSelected: (v) {
                  if (v == 'catalog:') {
                    unawaited(_openCatalog());
                    return;
                  }
                  setState(() {
                    if (v.startsWith('damage:')) {
                      _damagePreview = DamagePreview.values
                          .firstWhere((e) => e.name == v.substring(7));
                      return;
                    }
                    if (v == 'retry:') {
                      _changeShip();
                      return;
                    }
                    _preview = v.isEmpty ? null : v;
                    _previewLabel = null;
                    _previewManufacturer = null;
                    _changeShip();
                  });
                },
                itemBuilder: (_) => [
                  CheckedPopupMenuItem(
                      value: '',
                      checked: _preview == null,
                      child: const Text('FOLLOW LIVE SHIP')),
                  PopupMenuItem(
                      value: 'catalog:',
                      child: Text(_preview != null
                          ? 'CHANGE PREVIEW SHIP…'
                          : _catalogCount != null
                              ? 'PREVIEW SHIP CATALOG ($_catalogCount SHIPS)…'
                              : 'PREVIEW SHIP CATALOG…')),
                  if (_preview != null)
                    PopupMenuItem(
                        enabled: false,
                        height: 32,
                        child: Text(
                            'PREVIEWING ${(_previewLabel ?? _preview!).toUpperCase()}',
                            style: MongrelTheme.monoStyle(
                                size: 9, color: MongrelTheme.statusWarn))),
                  const PopupMenuDivider(),
                  const PopupMenuItem(
                      value: 'damage:live', child: Text('LIVE DAMAGE')),
                  const PopupMenuItem(
                      value: 'damage:healthy',
                      child: Text('SIMULATE HEALTHY SHIP')),
                  const PopupMenuItem(
                      value: 'damage:damaged',
                      child: Text('SIMULATE DAMAGED SHIP')),
                  const PopupMenuItem(
                      value: 'damage:destroyed',
                      child: Text('SIMULATE DESTROYED SHIP')),
                  const PopupMenuItem(
                      value: 'retry:', child: Text('RELOAD SHIP MODEL')),
                ],
                child: Padding(
                  padding: const EdgeInsets.only(top: 3),
                  child: Row(mainAxisSize: MainAxisSize.min, children: [
                    HudPill(
                        _simulated
                            ? 'SIMULATED'
                            : _preview != null
                                ? 'PREVIEW'
                                : _modelStatus.isNotEmpty
                                    ? _modelStatus
                                    : _mesh.source != null
                                        ? _mesh.source!.toUpperCase()
                                        : _mesh.imported
                                            ? 'IMPORTED MESH'
                                            : (id.raw.isEmpty
                                                ? 'NO ACTIVE SHIP'
                                                : 'FALLBACK MODEL'),
                        color: _preview == null && !_simulated
                            ? color
                            : MongrelTheme.statusWarn),
                    const Icon(Icons.arrow_drop_down,
                        size: 18, color: MongrelTheme.textSecondary),
                  ]),
                ),
              ),
            ],
          ),
        ),
        Expanded(
          child: LayoutBuilder(builder: (context, constraints) {
            return Stack(
              children: [
                Positioned.fill(
                  child: MouseRegion(
                    cursor: _dragging
                        ? SystemMouseCursors.grabbing
                        : SystemMouseCursors.grab,
                    child: Listener(
                      onPointerSignal: (event) {
                        if (event is PointerScrollEvent) {
                          GestureBinding.instance.pointerSignalResolver
                              .register(event, (e) {
                            final scroll = e as PointerScrollEvent;
                            _setZoom(_zoom *
                                math.exp(-scroll.scrollDelta.dy * .0015));
                          });
                        }
                      },
                      child: GestureDetector(
                        behavior: HitTestBehavior.opaque,
                        onDoubleTap: _reset,
                        onScaleStart: (_) {
                          _startZoom = _zoom;
                          setState(() {
                            _dragging = true;
                            _auto = false;
                          });
                        },
                        onScaleUpdate: (d) {
                          if (!d.focalPointDelta.dx.isFinite ||
                              !d.focalPointDelta.dy.isFinite) {
                            return;
                          }
                          _yaw = (_yaw + d.focalPointDelta.dx * .009) %
                              (2 * math.pi);
                          _pitch = (_pitch + d.focalPointDelta.dy * .007)
                              .clamp(-1.25, 1.35);
                          if (d.pointerCount > 1 && d.scale.isFinite) {
                            _zoom = (_startZoom * d.scale).clamp(.55, 2.2);
                          }
                          if (_animationTimer == null) _frame.value++;
                        },
                        onScaleEnd: (_) => setState(() => _dragging = false),
                        child: ClipRect(
                          child: RepaintBoundary(
                            child: CustomPaint(
                              painter: _HologramPainter(
                                  this, _mesh, ship, color, damage, live),
                              size: Size.infinite,
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
                Positioned(
                  left: 10,
                  top: 8,
                  child: IgnorePointer(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        _readout(
                            'HULL', telemetryText(hull, suffix: '%'), color),
                        const SizedBox(height: 8),
                        _readout('SHIELD', telemetryText(shield, suffix: '%'),
                            MongrelTheme.healthColor(shield)),
                      ],
                    ),
                  ),
                ),
                if (constraints.maxWidth > 300)
                  Positioned(
                    right: 10,
                    top: 8,
                    child: IgnorePointer(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.end,
                        children: [
                          HudPill(
                              landed
                                  ? 'LANDED'
                                  : widget.live
                                      ? (ship['name'] == null
                                          ? 'ON FOOT'
                                          : 'IN FLIGHT')
                                      : 'NO SIGNAL',
                              color: landed ? MongrelTheme.statusWarn : color),
                          const SizedBox(height: 5),
                          HudPill(
                              ship['gear'] == null
                                  ? 'GEAR —'
                                  : gear
                                      ? 'GEAR DEPLOYED'
                                      : 'GEAR RETRACTED',
                              color: gear
                                  ? MongrelTheme.statusWarn
                                  : MongrelTheme.textSecondary),
                        ],
                      ),
                    ),
                  ),
                Positioned(
                  left: 10,
                  bottom: 5,
                  right: 10,
                  child: IgnorePointer(
                    child: Row(
                      children: [
                        Expanded(
                          child: Text(
                            '${_mesh.vertices.length} VTX / ${_mesh.faces.length} FACES${_modelStatus.isEmpty ? "" : "  ·  $_modelStatus"}',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: MongrelTheme.monoStyle(size: 8, spacing: .4),
                          ),
                        ),
                        Text('${(_zoom * 100).round()}%',
                            style:
                                MongrelTheme.monoStyle(size: 8, spacing: .4)),
                      ],
                    ),
                  ),
                ),
              ],
            );
          }),
        ),
        if (_showDamage)
          DamageBreakdown(
            damage: damage,
            simulated: _simulated,
            onToggle: () => setState(() => _showDamage = false),
          ),
        Padding(
          padding: const EdgeInsets.fromLTRB(10, 4, 10, 8),
          child: Row(
            children: [
              Expanded(
                child: SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(children: [
                    Tooltip(
                      message: _showDamage
                          ? 'Hide damage breakdown'
                          : 'Show damage breakdown',
                      child: InkWell(
                        onTap: () => setState(() => _showDamage = !_showDamage),
                        child: HudPill(_showDamage ? 'DAMAGE' : 'SHOW DAMAGE',
                            color: damage.problems.isNotEmpty
                                ? MongrelTheme.statusWarn
                                : MongrelTheme.accent),
                      ),
                    ),
                    const SizedBox(width: 4),
                    Tooltip(
                      message:
                          'Cycle live, healthy, damaged and destroyed preview',
                      child: InkWell(
                        key: const ValueKey('damage-preview-toggle'),
                        onTap: () => setState(() {
                          _damagePreview = DamagePreview.values[
                              (_damagePreview.index + 1) %
                                  DamagePreview.values.length];
                        }),
                        child: HudPill(
                            _simulated
                                ? 'SIM ${_damagePreview.name.toUpperCase()}'
                                : 'TEST DAMAGE',
                            color: _simulated
                                ? MongrelTheme.statusWarn
                                : MongrelTheme.textSecondary),
                      ),
                    ),
                  ]),
                ),
              ),
              const SizedBox(width: 4),
              _button(
                  _auto ? Icons.pause : Icons.play_arrow,
                  _auto ? 'Pause auto-orbit' : 'Resume auto-orbit',
                  () => setState(() => _auto = !_auto),
                  active: _auto),
              const SizedBox(width: 3),
              _button(Icons.shield_outlined, 'Toggle shield shell',
                  () => setState(() => _shields = !_shields),
                  active: _shields),
              const SizedBox(width: 3),
              _button(Icons.grid_4x4, 'Toggle wireframe only',
                  () => setState(() => _wireOnly = !_wireOnly),
                  active: _wireOnly),
              const SizedBox(width: 3),
              _button(Icons.remove, 'Zoom out', () => _setZoom(_zoom - .15)),
              const SizedBox(width: 3),
              _button(Icons.add, 'Zoom in', () => _setZoom(_zoom + .15)),
              const SizedBox(width: 3),
              _button(Icons.center_focus_strong, 'Reset view', _reset),
            ],
          ),
        ),
      ],
    );
  }

  Widget _readout(String label, String value, Color color) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(label, style: MongrelTheme.monoStyle(size: 8, spacing: 1)),
          const SizedBox(height: 2),
          Text(value,
              style:
                  MongrelTheme.monoStyle(size: 15, color: color, spacing: 0)),
        ],
      );
}

class _DrawItem {
  final double depth;
  final Path path;
  final Color color;
  final double fill;
  final bool engine;
  _DrawItem(this.depth, this.path, this.color, this.fill,
      {this.engine = false});
}

class _HologramPainter extends CustomPainter {
  final _ShipHologram3DState s;
  final ShipMesh mesh;
  final Map<String, dynamic> ship;
  final Color color;
  final ShipDamage damage;
  final bool live;
  _HologramPainter(
      this.s, this.mesh, this.ship, this.color, this.damage, this.live)
      : super(repaint: s._frame);

  late Size size;
  late double scale;
  late Offset center;
  late double cy, sy, cp, sp, cr, sr;

  V3 rotate(V3 v, {bool floor = false}) {
    final x = v.x * cy + v.z * sy;
    final z = -v.x * sy + v.z * cy;
    final y = v.y;
    final y2 = y * cp - z * sp;
    final z2 = y * sp + z * cp;
    if (floor) return V3(x, y2, z2);
    return V3(x * cr - y2 * sr, x * sr + y2 * cr, z2);
  }

  static bool finite(V3 v) => v.x.isFinite && v.y.isFinite && v.z.isFinite;
  static bool validPoint(Offset p) =>
      p.dx.isFinite && p.dy.isFinite && p.dx.abs() < 1e6 && p.dy.abs() < 1e6;

  Offset _rawProject(V3 r) {
    final perspective = 7.5 / math.max(1.0, 7.5 - r.z);
    return Offset(center.dx + r.x * scale * perspective,
        center.dy - r.y * scale * perspective);
  }

  Offset project(V3 r) {
    final p = _rawProject(r);
    return validPoint(p) ? p : center;
  }

  Path pathOf(List<Offset> points, {bool close = true}) {
    final p = Path();
    if (points.isEmpty || points.any((p) => !validPoint(p))) return p;
    p.moveTo(points.first.dx, points.first.dy);
    for (var i = 1; i < points.length; i++) {
      p.lineTo(points[i].dx, points[i].dy);
    }
    if (close) p.close();
    return p;
  }

  @override
  void paint(Canvas canvas, Size size) {
    if (!size.width.isFinite ||
        !size.height.isFinite ||
        size.width <= 0 ||
        size.height <= 0) {
      return;
    }
    if (![s._time, s._bank, s._yaw, s._pitch, s._zoom]
        .every((v) => v.isFinite)) {
      return;
    }
    canvas.save();
    try {
      _paint(canvas, size);
    } finally {
      canvas.restore();
    }
  }

  void _paint(Canvas canvas, Size size) {
    this.size = size;
    final t = s._time;
    final vertical = telemetryNumber(ship['vertical_speed']) ?? 0;
    final attitude = (vertical / 100).clamp(-1.0, 1.0) * .08;
    final roll = s._bank + math.sin(t * .7) * .018;
    cy = math.cos(s._yaw);
    sy = math.sin(s._yaw);
    cp = math.cos(s._pitch);
    sp = math.sin(s._pitch);
    cr = math.cos(roll);
    sr = math.sin(roll);
    scale = math.min(size.width / 5.0, size.height / 3.65) * s._zoom;
    center = Offset(size.width / 2, size.height * .46);
    canvas.clipRect(Offset.zero & size);

    final glowRect = Rect.fromCircle(
        center: center, radius: math.max(size.width, size.height) * .55);
    canvas.drawRect(
        Offset.zero & size,
        Paint()
          ..shader = RadialGradient(colors: [
            color.withValues(alpha: .12),
            color.withValues(alpha: .035),
            Colors.transparent,
          ]).createShader(glowRect));

    const floorY = -.95;
    Offset floor(double x, double z) =>
        project(rotate(V3(x, floorY, z), floor: true));
    final grid = Path();
    for (var i = -6; i <= 6; i++) {
      final a = i * .4;
      final extent = math.sqrt(math.max(0, 2.65 * 2.65 - a * a));
      final p1 = floor(a, -extent), p2 = floor(a, extent);
      final p3 = floor(-extent, a), p4 = floor(extent, a);
      grid
        ..moveTo(p1.dx, p1.dy)
        ..lineTo(p2.dx, p2.dy);
      grid
        ..moveTo(p3.dx, p3.dy)
        ..lineTo(p4.dx, p4.dy);
    }
    canvas.drawPath(
        grid,
        Paint()
          ..color = color.withValues(alpha: .10)
          ..style = PaintingStyle.stroke
          ..strokeWidth = .7);

    Path floorRing(double radius,
        {double start = 0, double sweep = math.pi * 2, int count = 80}) {
      final pts = <Offset>[];
      for (var i = 0; i <= count; i++) {
        final a = start + sweep * i / count;
        pts.add(floor(math.cos(a) * radius, math.sin(a) * radius));
      }
      return pathOf(pts, close: false);
    }

    final base = floorRing(2.15);
    canvas.drawPath(base, Paint()..color = color.withValues(alpha: .045));
    for (final r in [1.65, 2.15, 2.4]) {
      canvas.drawPath(
          floorRing(r),
          Paint()
            ..color = color.withValues(alpha: r == 2.15 ? .5 : .2)
            ..style = PaintingStyle.stroke
            ..strokeWidth = r == 2.15 ? 1.3 : .8);
    }
    final ticks = Path();
    for (var i = 0; i < 60; i++) {
      final a = i * math.pi * 2 / 60;
      final r = i % 5 == 0 ? 2.4 : 2.28;
      final p = floor(math.cos(a) * 2.2, math.sin(a) * 2.2);
      final q = floor(math.cos(a) * r, math.sin(a) * r);
      ticks
        ..moveTo(p.dx, p.dy)
        ..lineTo(q.dx, q.dy);
    }
    canvas.drawPath(
        ticks,
        Paint()
          ..color = color.withValues(alpha: .4)
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1);
    for (var i = 0; i < 3; i++) {
      canvas.drawPath(
          floorRing(2.15,
              start: -t * .35 + i * math.pi * 2 / 3, sweep: .65, count: 16),
          Paint()
            ..color = color.withValues(alpha: .9)
            ..style = PaintingStyle.stroke
            ..strokeWidth = 2.4);
    }
    final pulseRadius = 1.65 + ((t * .35) % 1) * .75;
    canvas.drawPath(
        floorRing(pulseRadius),
        Paint()
          ..color = color.withValues(alpha: .22 * (1 - (t * .35) % 1))
          ..style = PaintingStyle.stroke);

    // Projection cone rising from the base.
    final left = floor(-1.5, 0), right = floor(1.5, 0);
    final cone = pathOf([
      left,
      right,
      Offset(center.dx + scale * 1.8, center.dy - scale * .5),
      Offset(center.dx - scale * 1.8, center.dy - scale * .5),
    ]);
    canvas.drawPath(
        cone,
        Paint()
          ..shader = LinearGradient(
            begin: Alignment.bottomCenter,
            end: Alignment.topCenter,
            colors: [color.withValues(alpha: .07), Colors.transparent],
          ).createShader(Rect.fromLTRB(center.dx - scale * 2, center.dy - scale,
              center.dx + scale * 2, center.dy + scale * 1.5)));

    final bob = math.sin(t * 1.3) * .035;
    V3 transform(V3 v) {
      // Slight attitude response derived from vertical speed.
      final ca = math.cos(attitude), sa = math.sin(attitude);
      final pitched = V3(v.x, v.y * ca + v.z * sa, -v.y * sa + v.z * ca);
      return rotate(pitched + V3(0, bob, 0));
    }

    final shield = shieldValue(ship);
    final faces = damage.shields;
    void drawShield(bool front) {
      if (!s._shields ||
          (shield == null && !faces.any((f) => f.value != null))) {
        return;
      }
      final e = mesh.extent;
      if (!finite(e)) return;
      final rx = e.x + .22, ry = math.max(.65, e.y + .3), rz = e.z + .22;
      V3 point(double lat, double lon) => V3(rx * math.cos(lat) * math.sin(lon),
          ry * math.sin(lat), rz * math.cos(lat) * math.cos(lon));
      double? faceValue(V3 p) {
        if (faces.length <= 1) {
          return faces.isNotEmpty ? (faces.first.value ?? shield) : shield;
        }
        String label;
        final frontBackOnly = faces.length == 2 &&
            faces.every((f) => f.label == 'FRONT' || f.label == 'REAR');
        if (frontBackOnly || p.z.abs() / rz >= p.x.abs() / rx) {
          label = p.z >= 0 ? 'FRONT' : 'REAR';
        } else {
          label = p.x * mesh.rightX >= 0 ? 'RIGHT' : 'LEFT';
        }
        for (final f in faces) {
          if (f.label == label) return f.value ?? shield;
        }
        final index =
            ((math.atan2(p.x, p.z) + math.pi) / (2 * math.pi) * faces.length)
                .floor()
                .clamp(0, faces.length - 1);
        return faces[index].value ?? shield;
      }

      Color faceColor(V3 p) {
        final v = faceValue(p);
        if (!live) return MongrelTheme.textSecondary;
        if (v != null && v <= 0) return MongrelTheme.statusCrit;
        return MongrelTheme.healthColor(v);
      }

      final pulse = .8 + .2 * math.sin(t * 1.5);
      void segment(V3 a, V3 b, int j) {
        final ra = transform(a), rb = transform(b);
        if (!finite(ra) || !finite(rb)) return;
        if (((ra.z + rb.z) >= 0) != front) return;
        final mid = (a + b) * .5;
        final v = faceValue(mid);
        if (v == null) return;
        if (v <= 0 && j % 3 != 0) return;
        if (v < 30 && j % 3 == 2) return;
        final c = faceColor(mid);
        final weak = v < 30;
        final alpha = weak
            ? (front ? .65 : .28) * (.65 + .35 * math.sin(t * 4))
            : (front ? .27 : .11) * pulse;
        canvas.drawLine(
            project(ra),
            project(rb),
            Paint()
              ..color = c.withValues(alpha: alpha.clamp(0.0, 1.0))
              ..strokeWidth = weak ? 1.3 : .8);
      }

      for (final lat in [-.95, -.45, 0.0, .45, .95]) {
        for (var j = 0; j < 48; j++) {
          final a = j * math.pi * 2 / 48, b = (j + 1) * math.pi * 2 / 48;
          segment(point(lat, a), point(lat, b), j);
        }
      }
      for (var j = 0; j < 12; j++) {
        final lon = j * math.pi * 2 / 12;
        for (var k = 0; k < 16; k++) {
          final a = -math.pi / 2 + k * math.pi / 16;
          final b = -math.pi / 2 + (k + 1) * math.pi / 16;
          segment(point(a, lon), point(b, lon), k);
        }
      }
      if (front) {
        for (var j = 0; j < 12; j++) {
          final a = j * math.pi * 2 / 12, b = (j + 1) * math.pi * 2 / 12;
          final ps = [
            point(-.45, a),
            point(-.45, b),
            point(.45, b),
            point(.45, a)
          ];
          final rs = ps.map(transform).toList();
          if (rs.fold<double>(0, (v, p) => v + p.z) > 0) {
            final mid = (ps[0] + ps[2]) * .5;
            final v = faceValue(mid);
            if (v != null && v > 0) {
              canvas.drawPath(
                  pathOf(rs.map(project).toList()),
                  Paint()
                    ..color = faceColor(mid)
                        .withValues(alpha: (v < 30 ? .08 : .035) * pulse));
            }
          }
        }
      }
    }

    drawShield(false);

    final rotated = mesh.vertices.map(transform).toList(growable: false);
    final projected = rotated.map(_rawProject).toList(growable: false);
    final items = <_DrawItem>[];
    final gear = telemetryOn(ship['gear']) || telemetryOn(ship['landed']);
    const light = V3(-.35, .8, .5);
    final scanY = math.sin(t * .9) * 2;
    final destroyed = live && damage.hull != null && damage.hull! <= 0;
    final damagePulse = .5 + .5 * math.sin(t * 5);
    DamageEntry? partDamage(MeshFace f, double x) {
      if (!live) return null;
      final side = x * mesh.rightX >= 0 ? 'right' : 'left';
      for (final part in damage.parts) {
        final id = part.id.replaceAll('-', '_').replaceAll(' ', '_');
        if (id == f.part.name ||
            id == '${side}_${f.part.name}' ||
            id == '${f.part.name}_$side') {
          return part;
        }
      }
      if (f.part == ShipPart.engine) {
        final thr = damage.system('thr');
        if (thr != null && thr.isProblem) return thr;
      }
      return null;
    }

    for (final f in mesh.faces) {
      if (f.part == ShipPart.gear && !gear) continue;
      final ids = f.indices;
      if (ids.length < 3 ||
          ids.any((i) =>
              i < 0 ||
              i >= rotated.length ||
              !finite(rotated[i]) ||
              !validPoint(projected[i]))) {
        continue;
      }
      var depth = 0.0;
      var localZ = 0.0;
      for (final i in ids) {
        depth += rotated[i].z;
        localZ += mesh.vertices[i].z;
      }
      depth /= ids.length;
      localZ /= ids.length;
      var normal = const V3(0, 1, 0);
      final a = rotated[ids[0]];
      for (var j = 1; j < ids.length - 1; j++) {
        final n = (rotated[ids[j]] - a).cross(rotated[ids[j + 1]] - a);
        if (n.dot(n) > 1e-12) {
          normal = n.unit;
          break;
        }
      }
      final lighting = normal.dot(light).abs().clamp(0.0, 1.0);
      var c = color;
      if (f.part == ShipPart.canopy) {
        c = Color.lerp(color, Colors.white, .45)!;
      } else if (f.part == ShipPart.gear) {
        c = MongrelTheme.statusWarn;
      } else if (f.part == ShipPart.detail) {
        c = Color.lerp(color, const Color(0xFF8AFFE5), .25)!;
      }
      var localX = 0.0;
      for (final i in ids) {
        localX += mesh.vertices[i].x;
      }
      localX /= ids.length;
      final pd = partDamage(f, localX);
      if (destroyed) {
        c = const Color(0xFF8F2435);
      } else if (pd != null && pd.isProblem) {
        final pc =
            pd.severity == 'destroyed' ? const Color(0xFF8F2435) : pd.color;
        c = pd.flashing ? Color.lerp(pc, Colors.white, .22 * damagePulse)! : pc;
      }
      final scan = math.max(0.0, 1 - (localZ - scanY).abs() * 3);
      final depthLight = ((depth + 2) / 4).clamp(0.0, 1.0);
      final alpha =
          (.28 + .42 * depthLight + .18 * lighting + .2 * scan).clamp(0.0, 1.0);
      items.add(_DrawItem(
        depth,
        pathOf([for (final i in ids) projected[i]]),
        c.withValues(alpha: alpha),
        (.08 +
            lighting * .25 +
            scan * .12 +
            (f.part == ShipPart.canopy ? .12 : 0)),
      ));
    }

    final engines =
        !destroyed && telemetryOn(ship['engines']) && ship['power'] != false;
    if (engines) {
      final speed = (telemetryNumber(ship['speed']) ?? 0).abs();
      final boostRaw = ship['boost'];
      final boosting = telemetryOn(ship['boosting']) ||
          telemetryOn(ship['boost_active']) ||
          (boostRaw is bool && boostRaw);
      final boost = telemetryNumber(boostRaw) ?? 0;
      final intensity = (.35 +
              .65 * (speed / 250).clamp(0.0, 1.0) +
              (boosting ? .55 * (boost > 0 ? boost / 100 : 1) : 0))
          .clamp(.0, 1.8);
      for (var j = 0; j < mesh.engines.length; j++) {
        final e = mesh.engines[j];
        if (!finite(e) ||
            !mesh.engineRadius.isFinite ||
            mesh.engineRadius < 0) {
          continue;
        }
        final flicker = 1 + .09 * math.sin(t * 23 + j * 2.1);
        final len = (.18 + .65 * intensity) * flicker;
        final r = mesh.engineRadius;
        final tip = transform(e + V3(0, 0, -len));
        final ring = List.generate(10, (k) {
          final a = k * math.pi * 2 / 10;
          return transform(e + V3(math.cos(a) * r, math.sin(a) * r, 0));
        });
        final engineColor = boosting
            ? MongrelTheme.statusWarn
            : Color.lerp(color, Colors.white, .35)!;
        for (var k = 0; k < ring.length; k++) {
          final a = ring[k], b = ring[(k + 1) % ring.length];
          items.add(_DrawItem(
              (a.z + b.z + tip.z) / 3,
              pathOf([project(a), project(b), project(tip)]),
              engineColor.withValues(alpha: .32),
              .32,
              engine: true));
        }
        final ec = transform(e);
        items.add(_DrawItem(
            ec.z + .015, pathOf(ring.map(project).toList()), engineColor, .85,
            engine: true));
      }
    }

    items.sort((a, b) => a.depth.compareTo(b.depth));
    final glow = Path();
    final fillPaint = Paint()..style = PaintingStyle.fill;
    final edgePaint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = .85
      ..strokeJoin = StrokeJoin.round;
    for (final item in items) {
      if (!s._wireOnly || item.engine) {
        if (!item.engine) {
          fillPaint.color = const Color(0xFF041019).withValues(alpha: .48);
          canvas.drawPath(item.path, fillPaint);
        }
        fillPaint.color =
            item.color.withValues(alpha: item.fill.clamp(0.0, 1.0));
        canvas.drawPath(item.path, fillPaint);
      }
      if (!item.engine) {
        edgePaint.color = item.color;
        canvas.drawPath(item.path, edgePaint);
        glow.addPath(item.path, Offset.zero);
      }
    }
    canvas.drawPath(
        glow,
        Paint()
          ..color = color.withValues(alpha: .16)
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2.6);

    if (engines) {
      for (final e in mesh.engines) {
        if (!finite(e)) continue;
        final p = project(transform(e));
        final radius = math.max(3.0, scale * mesh.engineRadius * 2.5);
        if (!radius.isFinite || radius > 1e6) continue;
        canvas.drawCircle(
            p,
            radius,
            Paint()
              ..shader = RadialGradient(colors: [
                Color.lerp(color, Colors.white, .5)!.withValues(alpha: .35),
                Colors.transparent,
              ]).createShader(Rect.fromCircle(center: p, radius: radius)));
      }
    }

    drawShield(true);

    if (live) {
      final markers = <DamageEntry>[
        ...damage.parts.where((p) => p.isProblem),
        ...damage.systems.where((p) => p.isProblem),
      ];
      if (destroyed) {
        markers.insert(
            0,
            const DamageEntry(
                id: 'hull',
                label: 'Hull',
                status: 'DESTROYED',
                severity: 'destroyed'));
      }
      final e = finite(mesh.extent) ? mesh.extent : const V3(1, 1, 1);
      V3 anchor(String id) {
        if (id.contains('thr') || id.contains('engine')) {
          if (mesh.engines.isNotEmpty) return mesh.engines.first;
          return V3(0, 0, -e.z * .65);
        }
        if (id.contains('wing')) {
          final side = id.contains('left') ? -mesh.rightX : mesh.rightX;
          return V3(side * e.x * .65, 0, 0);
        }
        switch (id) {
          case 'shld':
            return V3(e.x * .35, e.y * .5, e.z * .25);
          case 'cool':
            return V3(-e.x * .3, 0, -e.z * .2);
          case 'wpn':
          case 'misl':
            return V3(e.x * .55, 0, e.z * .3);
          case 'qdrv':
            return V3(0, 0, -e.z * .35);
          case 'radr':
          case 'prox':
            return V3(0, e.y * .3, e.z * .65);
          case 'hit':
            return V3(-e.x * .45, 0, e.z * .1);
          default:
            return const V3(0, 0, 0);
        }
      }

      final count = math.min(markers.length, size.height < 220 ? 2 : 4);
      for (var i = 0; i < count; i++) {
        final marker = markers[i];
        final pos = project(transform(anchor(marker.id)));
        final c = marker.severity == 'destroyed'
            ? MongrelTheme.statusCrit
            : marker.color;
        final opacity = marker.flashing ? .65 + .35 * damagePulse : 1.0;
        canvas.drawCircle(
            pos,
            5 + 3 * damagePulse,
            Paint()
              ..color = c.withValues(alpha: opacity)
              ..style = PaintingStyle.stroke
              ..strokeWidth = 1.5);
        canvas.drawCircle(pos, 2, Paint()..color = c);
        if (size.width >= 300 && size.height >= 150) {
          final right = i.isEven;
          final labelY =
              (size.height * .30 + (i ~/ 2) * math.min(42.0, size.height * .23))
                  .clamp(8.0, math.max(8.0, size.height - 30))
                  .toDouble();
          final tp = TextPainter(
            text: TextSpan(
              text:
                  '${marker.label.toUpperCase()}  ${marker.severity == "critical" ? "CRITICAL" : marker.severity == "caution" ? "CAUTION" : marker.severity.toUpperCase()}',
              style: MongrelTheme.monoStyle(
                  size: 8, color: c, weight: FontWeight.w700, spacing: .2),
            ),
            textDirection: TextDirection.ltr,
            maxLines: 1,
            ellipsis: '…',
          )..layout(maxWidth: math.max(40, size.width * .43));
          final x = right ? size.width - tp.width - 14 : 10.0;
          final end =
              Offset(right ? x - 3 : x + tp.width + 3, labelY + tp.height / 2);
          canvas.drawLine(
              pos,
              end,
              Paint()
                ..color = c.withValues(alpha: .55)
                ..strokeWidth = .8);
          canvas.drawRect(
              Rect.fromLTWH(x - 3, labelY - 2, tp.width + 6, tp.height + 4),
              Paint()..color = const Color(0xD9051017));
          tp.paint(canvas, Offset(x, labelY));
          tp.dispose();
        }
      }
    }

    // Nose direction marker.
    final nose = transform(V3(0, 0, mesh.extent.z + .12));
    final noseEnd = transform(V3(0, 0, mesh.extent.z + .48));
    canvas.drawLine(
        project(nose),
        project(noseEnd),
        Paint()
          ..color = MongrelTheme.statusWarn.withValues(alpha: .8)
          ..strokeWidth = 1.3);

    final scan = Paint()..color = Colors.black.withValues(alpha: .13);
    for (double y = 0; y < size.height; y += 3) {
      canvas.drawRect(Rect.fromLTWH(0, y, size.width, 1), scan);
    }
    final sweep = ((t * .18) % 1) * size.height;
    canvas.drawRect(
        Rect.fromLTWH(0, sweep, size.width, 18),
        Paint()
          ..shader = LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: [Colors.transparent, color.withValues(alpha: .045)],
          ).createShader(Rect.fromLTWH(0, sweep, size.width, 18)));
  }

  @override
  bool shouldRepaint(covariant _HologramPainter oldDelegate) => true;
}
