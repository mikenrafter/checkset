class HealthScreen {
  bool _loading = true;
  Object? _d;
  int _token = 0;

  Future<void> _load() async {
    final token = Reading.begin('health');
    _token = token;
    final d = await Reading.load('health');
    if (token != _token) return;
    Reading.announce('health', d);
    _loading = false;
    _d = d;
  }

  Object build() {
    return PendingContent(pending: _loading && _d == null, memoryId: 'health', child: _d ?? 'health');
  }
}
