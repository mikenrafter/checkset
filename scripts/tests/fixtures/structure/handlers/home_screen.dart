class HomeScreen {
  bool _loading = true;
  Object? _d;
  int _token = 0;

  Future<void> _load() async {
    final token = Reading.begin('home');
    _token = token;
    final d = await Reading.load('home');
    if (token != _token) return;
    Reading.announce('home', d);
    _loading = false;
    _d = d;
  }

  Object build() {
    return PendingContent(pending: _loading && _d == null, memoryId: 'home', child: _d ?? 'home');
  }
}
