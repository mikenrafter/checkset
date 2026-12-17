class SleepScreen extends LoadingScreen {
  @override
  String get key => 'sleep';

  Object build() => section((data) => data ?? 'sleep');
}
