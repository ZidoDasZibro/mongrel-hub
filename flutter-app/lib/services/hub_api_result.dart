/// Shared result and error types for [HubApi] calls.
class HubApiError {
  final String message;
  final int? statusCode;
  final String? detail;

  const HubApiError(this.message, {this.statusCode, this.detail});

  bool get isUnauthorized => statusCode == 401;

  /// Legacy map shape expected by existing HubApi callers.
  Map<String, dynamic> toLegacyMap() => {
        'error': statusCode ?? message,
        if (detail != null) 'detail': detail,
      };

  @override
  String toString() => detail ?? message;
}

class HubApiResult<T> {
  final T? data;
  final HubApiError? error;

  const HubApiResult.ok(T this.data) : error = null;
  const HubApiResult.fail(HubApiError this.error) : data = null;

  bool get isOk => error == null && data != null;

  T get requireData {
    if (isOk) return data as T;
    throw StateError('HubApiResult failed: $error');
  }
}
