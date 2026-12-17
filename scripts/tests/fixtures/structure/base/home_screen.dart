class HomeScreen extends LoadingScreen {
  @override
  String get key => 'home';

  Object build() => section((data) => data ?? 'home');
}
