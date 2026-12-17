class HealthScreen extends LoadingScreen {
  @override
  String get key => 'health';

  Object build() => section((data) => data ?? 'health');
}
