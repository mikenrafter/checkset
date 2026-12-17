class SleepScreen {
  bool _loading = true;
  Object? _d;
  int _token = 0;

  Future<void> _load() async {
    final token = Reading.begin('sleep');
    _token = token;
    final d = await Reading.load('sleep');
    if (token != _token) return;
    Reading.announce('sleep', d);
    _loading = false;
    _d = d;
  }

  Object build() {
    return PendingContent(pending: _loading && _d == null, memoryId: 'sleep', child: _d ?? 'sleep');
  }
}
