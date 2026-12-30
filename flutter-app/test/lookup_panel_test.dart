import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mongrel_hub/services/hub_api.dart';
import 'package:mongrel_hub/widgets/lookup_panel.dart';

http.Response jsonResponse(Object data, [int status = 200]) => http.Response(
      jsonEncode(data),
      status,
      headers: {'content-type': 'application/json; charset=utf-8'},
    );

void main() {
  testWidgets('lookup shows loading, results, empty and error states', (
    tester,
  ) async {
    final requests = <http.Request>[];
    var pending = Completer<http.Response>();
    final api = HubApi(
      baseUrl: 'http://hub.test',
      token: 'test-token',
      client: MockClient((request) {
        requests.add(request);
        pending = Completer<http.Response>();
        return pending.future;
      }),
    );
    addTearDown(api.close);

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(width: 500, height: 700, child: LookupPanel(api: api)),
        ),
      ),
    );

    final input = find.byKey(const ValueKey('lookup-input'));
    final submit = find.byKey(const ValueKey('lookup-submit'));

    await tester.tap(submit);
    await tester.pump();
    expect(requests, isEmpty);
    expect(find.text('Enter an ore or commodity name.'), findsOneWidget);

    await tester.enterText(input, 'Laranite & Gold');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pump();
    expect(find.text('Loading…'), findsOneWidget);
    expect(requests.single.url.path, '/api/lookup');
    expect(requests.single.url.queryParameters, {'q': 'Laranite & Gold'});
    expect(requests.single.headers['X-Mongrel-Token'], 'test-token');

    pending.complete(
      jsonResponse({
        'query': 'Laranite & Gold',
        'is_ore': true,
        'matching_ores': [
          {'ore': 'Laranite', 'base_signal': 3825, 'systems': 'SP'},
        ],
        'price': {'name': 'Laranite', 'value': 8400},
        'crafts_into': ['Armor plates', 'Components'],
        'inventory_matches': [
          {
            'name': 'Laranite crate',
            'quantity': 0,
            'location': null,
            'quality': 700,
          },
        ],
        'note': 'Test note',
      }),
    );
    await tester.pumpAndSettle();
    expect(find.text('Loading…'), findsNothing);
    expect(find.text('Signal: 3825 · Systems: Stanton, Pyro'), findsOneWidget);
    expect(find.text('Laranite: 8400'), findsOneWidget);
    expect(find.text('Armor plates, Components'), findsOneWidget);
    expect(
      find.text('Quantity: 0 · Location: — · Quality: 700'),
      findsOneWidget,
    );
    expect(find.text('Test note'), findsOneWidget);

    await tester.enterText(input, 'zzqxgibberish');
    await tester.tap(submit);
    await tester.pump();
    pending.complete(
      jsonResponse({
        'query': 'zzqxgibberish',
        'matching_ores': null,
        'price': null,
        'note': 'Test note',
      }),
    );
    await tester.pumpAndSettle();
    expect(find.text('No results'), findsOneWidget);

    await tester.enterText(input, 'Quantanium');
    await tester.tap(submit);
    await tester.pump();
    pending.complete(jsonResponse({'detail': 'failed'}, 500));
    await tester.pumpAndSettle();
    expect(find.text('Lookup failed (HTTP 500)'), findsOneWidget);
  });
}
