import 'package:flutter/material.dart';
import 'services/hub_settings.dart';
import 'theme/mongrel_theme.dart';
import 'screens/dashboard_screen.dart';
import 'screens/login_screen.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final hubUrl = await HubSettings.loadOrDiscover();
  runApp(MongrelHubApp(hubUrl: hubUrl));
}

class MongrelHubApp extends StatelessWidget {
  /// Hub base URL loaded from saved settings (platform default otherwise).
  final String? hubUrl;
  const MongrelHubApp({super.key, this.hubUrl});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Mongrel Hub',
      theme: MongrelTheme.dark,
      debugShowCheckedModeBanner: false,
      home: _AuthGate(hubUrl: hubUrl),
    );
  }
}

/// Shows the Discord login first, then the dashboard.
class _AuthGate extends StatefulWidget {
  final String? hubUrl;
  const _AuthGate({this.hubUrl});

  @override
  State<_AuthGate> createState() => _AuthGateState();
}

class _AuthGateState extends State<_AuthGate> {
  bool _entered = false;
  String? _token;
  late String? _hubUrl = widget.hubUrl;

  @override
  Widget build(BuildContext context) {
    if (!_entered) {
      return LoginScreen(
        hubUrl: _hubUrl,
        onHubChanged: (url) => setState(() => _hubUrl = url),
        onLoggedIn: (token) => setState(() {
          _token = token;
          _entered = true;
        }),
        onSkip: () => setState(() {
          _token = null;
          _entered = true;
        }),
      );
    }
    return DashboardScreen(hubUrl: _hubUrl, token: _token);
  }
}
