package app.notesmcp.android.core.result

/** Outcome of an action: a value or a typed [AppError]. Expected failures never throw. */
sealed interface AppResult<out T> {
    data class Success<out T>(val value: T) : AppResult<T>

    data class Failure(val error: AppError) : AppResult<Nothing>
}

inline fun <T, R> AppResult<T>.map(transform: (T) -> R): AppResult<R> = when (this) {
    is AppResult.Success -> AppResult.Success(transform(value))
    is AppResult.Failure -> this
}

inline fun <T, R> AppResult<T>.flatMap(transform: (T) -> AppResult<R>): AppResult<R> = when (this) {
    is AppResult.Success -> transform(value)
    is AppResult.Failure -> this
}

inline fun <T> AppResult<T>.onFailure(action: (AppError) -> Unit): AppResult<T> {
    if (this is AppResult.Failure) action(error)
    return this
}

/** The value, or null when this is a failure. */
fun <T> AppResult<T>.getOrNull(): T? = (this as? AppResult.Success)?.value

/** The error, or null when this is a success. */
fun <T> AppResult<T>.errorOrNull(): AppError? = (this as? AppResult.Failure)?.error
