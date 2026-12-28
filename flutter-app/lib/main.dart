import 'package:flutter/material.dart';
import 'theme/mongrel_theme.dart';
import 'screens/dashboard_screen.dart';

void main() {
  runApp(const MongrelHubApp());
}

class MongrelHubApp extends StatelessWidget {
  const MongrelHubApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Mongrel Hub',
      theme: MongrelTheme.dark,
      debugShowCheckedModeBanner: false,
      home: const DashboardScreen(),
    );
  }
}
