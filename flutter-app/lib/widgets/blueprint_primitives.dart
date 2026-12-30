import 'package:flutter/material.dart';
import '../models/blueprint_farmer.dart';
import '../theme/mongrel_theme.dart';
import 'cockpit_panel.dart';

Widget bpMuted(String text) => Text(text,
    style: const TextStyle(
        color: MongrelTheme.textSecondary, fontSize: 12, height: 1.4));

Widget bpPrimary(String text, {double size = 13}) => Text(text,
    style: TextStyle(
        color: MongrelTheme.textPrimary,
        fontSize: size,
        fontWeight: FontWeight.w600,
        height: 1.35));

Widget bpLine(String text, {Color color = MongrelTheme.textSecondary}) =>
    Padding(
      padding: const EdgeInsets.only(top: 5),
      child:
          Text(text, style: TextStyle(color: color, fontSize: 12, height: 1.4)),
    );

Widget bpPanel(String title, Widget child,
        {Color? color, EdgeInsets padding = const EdgeInsets.all(16)}) =>
    CockpitPanel(
      title: title,
      shrinkWrap: true,
      accentColor: color,
      padding: padding,
      child: child,
    );

Widget bpBadge(String text, Color color) => Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 4),
      decoration: BoxDecoration(
        color: color.withValues(alpha: .10),
        border: Border.all(color: color.withValues(alpha: .45)),
      ),
      child: Text(text.toUpperCase(),
          style: MongrelTheme.monoStyle(
              size: 10, color: color, weight: FontWeight.w700, spacing: .4)),
    );

Color bpStatusColor(dynamic status) => switch (status) {
      'UNLOCKED' => MongrelTheme.statusOk,
      'REP_NEEDED' => MongrelTheme.statusWarn,
      'UNAVAILABLE' => MongrelTheme.statusCrit,
      'UNKNOWN_REP' => MongrelTheme.accent,
      _ => MongrelTheme.statusWarn,
    };

Widget bpStatus(BpMap m) {
  final status = m['status'];
  final label = status == 'UNKNOWN_REP'
      ? 'SET REP'
      : bpText(m['label'], bpText(status, 'UNKNOWN'));
  final badge = bpBadge(label, bpStatusColor(status));
  return status == 'UNKNOWN_REP'
      ? Tooltip(message: bpText(m['label']), child: badge)
      : badge;
}

Widget bpMetric(String value, String label,
        {Color color = MongrelTheme.textPrimary}) =>
    Container(
      constraints: const BoxConstraints(minWidth: 88),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: const ShapeDecoration(
        color: Color(0xFF061017),
        shape: BeveledRectangleBorder(
          borderRadius: BorderRadius.all(Radius.circular(6)),
          side: BorderSide(color: MongrelTheme.panelBorder),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(value,
              style: MongrelTheme.monoStyle(
                  size: 17, color: color, weight: FontWeight.w700, spacing: 0)),
          const SizedBox(height: 5),
          bpMuted(label),
        ],
      ),
    );

Widget bpButton(String text, IconData icon, VoidCallback? onPressed,
        {bool primary = false, Key? key}) =>
    OutlinedButton.icon(
      key: key,
      onPressed: onPressed,
      icon: Icon(icon, size: 15),
      label: Text(text),
      style: OutlinedButton.styleFrom(
        foregroundColor:
            primary ? MongrelTheme.background : MongrelTheme.accent,
        backgroundColor: primary ? MongrelTheme.accent : MongrelTheme.panel,
        disabledForegroundColor:
            MongrelTheme.textSecondary.withValues(alpha: .6),
        side: BorderSide(
            color: primary ? MongrelTheme.accent : MongrelTheme.panelBorder),
        shape: const BeveledRectangleBorder(
            borderRadius: BorderRadius.all(Radius.circular(5))),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        minimumSize: const Size(0, 34),
        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
        textStyle: MongrelTheme.monoStyle(
            size: 10, weight: FontWeight.w700, spacing: .5),
      ),
    );

Widget bpChoice(String text, bool selected, VoidCallback onTap, {Key? key}) =>
    InkWell(
      key: key,
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 11),
        decoration: BoxDecoration(
          color: selected
              ? MongrelTheme.accent.withValues(alpha: .13)
              : MongrelTheme.panel,
          border: Border(
              bottom: BorderSide(
                  color:
                      selected ? MongrelTheme.accent : MongrelTheme.panelBorder,
                  width: 2)),
        ),
        child: Text(text,
            style: MongrelTheme.monoStyle(
                size: 10,
                color:
                    selected ? MongrelTheme.accent : MongrelTheme.textSecondary,
                weight: FontWeight.w600)),
      ),
    );

InputDecoration bpInput(String hint) => InputDecoration(
      hintText: hint,
      hintStyle:
          const TextStyle(color: MongrelTheme.textSecondary, fontSize: 13),
      isDense: true,
      filled: true,
      fillColor: const Color(0xFF061017),
      contentPadding: const EdgeInsets.symmetric(horizontal: 11, vertical: 12),
      enabledBorder: const OutlineInputBorder(
          borderRadius: BorderRadius.zero,
          borderSide: BorderSide(color: MongrelTheme.panelBorder)),
      focusedBorder: const OutlineInputBorder(
          borderRadius: BorderRadius.zero,
          borderSide: BorderSide(color: MongrelTheme.accent)),
      border: const OutlineInputBorder(borderRadius: BorderRadius.zero),
    );

Widget bpDropdown(
        {required String value,
        required Map<String, String> items,
        required ValueChanged<String>? onChanged,
        Key? key}) =>
    Container(
      padding: const EdgeInsets.symmetric(horizontal: 9),
      decoration: BoxDecoration(
        color: const Color(0xFF061017),
        border: Border.all(color: MongrelTheme.panelBorder),
      ),
      child: DropdownButtonHideUnderline(
        child: DropdownButton<String>(
          key: key,
          value: items.containsKey(value) ? value : null,
          isExpanded: true,
          isDense: false,
          dropdownColor: MongrelTheme.panel,
          iconEnabledColor: MongrelTheme.accent,
          style: const TextStyle(color: MongrelTheme.textPrimary, fontSize: 12),
          items: [
            for (final e in items.entries)
              DropdownMenuItem<String>(
                value: e.key,
                child:
                    Text(e.value, maxLines: 1, overflow: TextOverflow.ellipsis),
              ),
          ],
          onChanged: onChanged == null
              ? null
              : (v) {
                  if (v != null) onChanged(v);
                },
        ),
      ),
    );

Widget bpBanner(String text, Color color,
        {VoidCallback? onClose, Widget? action}) =>
    Container(
      margin: const EdgeInsets.only(top: 8),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
      decoration: BoxDecoration(
        color: color.withValues(alpha: .10),
        border: Border.all(color: color.withValues(alpha: .5)),
      ),
      child: Row(children: [
        Icon(Icons.info_outline, size: 17, color: color),
        const SizedBox(width: 8),
        Expanded(
            child: Text(text, style: TextStyle(color: color, fontSize: 12))),
        if (action != null) action,
        if (onClose != null)
          IconButton(
            tooltip: 'Dismiss',
            visualDensity: VisualDensity.compact,
            onPressed: onClose,
            icon: Icon(Icons.close, size: 16, color: color),
          ),
      ]),
    );

class BlueprintDisclosure extends StatefulWidget {
  final String title;
  final Widget child;
  final Widget? trailing;
  const BlueprintDisclosure(
      {super.key, required this.title, required this.child, this.trailing});
  @override
  State<BlueprintDisclosure> createState() => _BlueprintDisclosureState();
}

class _BlueprintDisclosureState extends State<BlueprintDisclosure> {
  bool open = false;
  @override
  Widget build(BuildContext context) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          InkWell(
            onTap: () => setState(() => open = !open),
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 9),
              child: Row(children: [
                Icon(open ? Icons.expand_less : Icons.expand_more,
                    size: 17, color: MongrelTheme.accent),
                const SizedBox(width: 5),
                Expanded(
                  child: Text(widget.title,
                      style: const TextStyle(
                          color: MongrelTheme.accent, fontSize: 12)),
                ),
                if (widget.trailing != null) ...[
                  const SizedBox(width: 6),
                  Flexible(child: widget.trailing!),
                ],
              ]),
            ),
          ),
          if (open)
            Padding(
              padding: const EdgeInsets.only(left: 4, bottom: 8),
              child: widget.child,
            ),
        ],
      );
}
