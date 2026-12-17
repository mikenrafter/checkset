// The adopted shape (edge stack4, l1 a765cc11b): one base each screen extends.
// See references/structure.md "Fixture".
class PendingContent {
  PendingContent({required bool pending, required Object child, String? memoryId});
}

class Reading {
  static int begin(String key) => 0;
  static Future<Object?> load(String key) async => null;
  static void announce(String key, Object? value) {}
}

abstract class LoadingScreen {
  bool _loading = true;
  Object? _d;
  int _token = 0;

  String get key;

  Future<void> reload() async {
    final token = Reading.begin(key);
    _token = token;
    final d = await Reading.load(key);
    if (token != _token) return;
    Reading.announce(key, d);
    _loading = false;
    _d = d;
  }

  Object section(Object Function(Object? data) draw) {
    return PendingContent(pending: _loading && _d == null, memoryId: key, child: draw(_d));
  }
}
