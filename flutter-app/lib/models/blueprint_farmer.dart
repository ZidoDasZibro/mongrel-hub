import 'dart:convert';

typedef BpMap = Map<String, dynamic>;

BpMap bpMap(dynamic v) =>
    v is Map ? Map<String, dynamic>.from(v) : <String, dynamic>{};
List<BpMap> bpList(dynamic v) =>
    v is List ? v.whereType<Map>().map(bpMap).toList() : <BpMap>[];
List<String> bpStrings(dynamic v) => v is List
    ? v.where((e) => e != null).map((e) => '$e').toList()
    : <String>[];
String bpText(dynamic v, [String fallback = '']) =>
    v == null || '$v'.isEmpty ? fallback : '$v';
int bpInt(dynamic v) => v is num ? v.toInt() : int.tryParse('$v') ?? 0;

String bpNum(dynamic v) {
  if (v == null) return '—';
  final n = v is num ? v : num.tryParse('$v');
  if (n == null || !n.isFinite) return '—';
  final fixed = n.toStringAsFixed(1);
  final parts = fixed.split('.');
  final whole = parts[0]
      .replaceAllMapped(RegExp(r'(\d)(?=(\d{3})+(?!\d))'), (m) => '${m[1]},');
  return parts[1] == '0' ? whole : '$whole.${parts[1]}';
}

String bpMoney(dynamic v) => v == null ? 'Not listed' : '${bpNum(v)} aUEC';
String bpPct(dynamic v) => v is num ? '${bpNum(v * 100)}%' : 'Unknown';

/// Display timestamps in Europe/Berlin, including the EU daylight-saving rules.
String bpDate(dynamic v) {
  if (v == null || '$v'.isEmpty) return '—';
  final parsed = DateTime.tryParse('$v');
  if (parsed == null) return '$v';
  final utc = parsed.toUtc();
  DateTime lastSunday(int month) {
    final last = DateTime.utc(utc.year, month + 1, 0, 1);
    return last.subtract(Duration(days: last.weekday % 7));
  }

  final summer = !utc.isBefore(lastSunday(3)) && utc.isBefore(lastSunday(10));
  final d = utc.add(Duration(hours: summer ? 2 : 1));
  String two(int n) => n.toString().padLeft(2, '0');
  return '${two(d.day)}/${two(d.month)}/${d.year} ${two(d.hour)}:${two(d.minute)} ${summer ? 'CEST' : 'CET'}';
}

String bpPlace(BpMap m) {
  final systems = bpStrings(m['systems']).join(', ');
  final locs = bpStrings(m['locations']);
  if (systems.isEmpty && locs.isEmpty) return 'Location not listed';
  final count =
      m['location_count'] is num ? bpInt(m['location_count']) : locs.length;
  final location =
      locs.take(4).join(', ') + (count > 4 ? ' +${count - 4}' : '');
  return [systems, location].where((s) => s.isNotEmpty).join(' · ');
}

class BlueprintCatalog {
  final BpMap data;
  BlueprintCatalog(this.data);
  List<BpMap> get items => bpList(data['items']);
  List<String> get categories => bpStrings(data['categories']);
  BpMap get metadata => bpMap(data['catalog']);
  int get total => bpInt(data['total']);
  int get offset => bpInt(data['offset']);
  int get limit => data['limit'] == null ? 40 : bpInt(data['limit']);
  int get ownedCount => bpInt(data['owned_count']);
}

class BlueprintPlan {
  final BpMap data;
  BlueprintPlan(this.data);
  BpMap get blueprint => bpMap(data['blueprint']);
  BpMap get ownership => bpMap(data['ownership']);
  BpMap get recommended => bpMap(data['recommended']);
  List<BpMap> get sources => bpList(data['sources']);
  List<BpMap> get alternatives => bpList(data['alternative_routes']);
  List<BpMap> get reputation => bpList(data['reputation']);
  String get summary => bpText(data['summary']);
}

class BlueprintSession {
  final BpMap data;
  BlueprintSession(this.data);
  BpMap get session => bpMap(data['session']);
  BpMap get sync => bpMap(data['sync']);
  BpMap get target => bpMap(session['target']);
  String get signature => jsonEncode([
        bpMap(sync['history'])['running'],
        sync['missions_seen'],
        sync['missions_completed'],
        sync['blueprints_received'],
        bpList(session['drops']).length,
      ]);
}
