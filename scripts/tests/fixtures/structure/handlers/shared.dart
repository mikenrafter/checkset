// Synthetic copy of edge d3c53c24c (early loading rework): shared loading handlers that every
// screen wires up by hand. See references/structure.md "Fixture".
class PendingContent {
  PendingContent({required bool pending, required Object child, String? memoryId});
}

class Reading {
  static int begin(String key) => 0;
  static Future<Object?> load(String key) async => null;
  static void announce(String key, Object? value) {}
}
