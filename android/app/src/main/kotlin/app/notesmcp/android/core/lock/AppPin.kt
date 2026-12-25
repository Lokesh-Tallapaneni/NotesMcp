package app.notesmcp.android.core.lock

import app.notesmcp.android.core.logging.AppLog
import app.notesmcp.android.core.time.AppClock
import java.io.IOException
import java.security.MessageDigest
import java.security.SecureRandom
import java.time.Duration
import java.time.Instant
import java.util.Base64
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec

const val PIN_MIN_LENGTH = 4
const val PIN_MAX_LENGTH = 8

/** Wrong tries allowed before each further one makes the next try wait. */
const val PIN_FREE_TRIES = 5

private val FIRST_WAIT: Duration = Duration.ofSeconds(30)
private val LONGEST_WAIT: Duration = Duration.ofHours(1)
private const val ITERATIONS = 120_000
private const val KEY_BITS = 256
private const val SALT_BYTES = 16

/** What is kept on the phone for the app PIN: never the PIN itself. */
data class PinRecord(val hash: String, val salt: String, val wrongTries: Int = 0, val waitUntil: Instant? = null)

/** Where [AppPin] keeps its [PinRecord]; null when no PIN is set. */
interface PinStore {
    fun read(): PinRecord?

    /** Throws [java.io.IOException] when the record could not be kept. */
    fun write(record: PinRecord?)
}

sealed interface PinCheck {
    data object Right : PinCheck

    /** [triesLeft] before a wrong try starts making the next one wait; 0 once they do. */
    data class Wrong(val triesLeft: Int) : PinCheck

    data class Wait(val until: Instant) : PinCheck
}

/** Whether [pin] may be an app PIN: digits only, [PIN_MIN_LENGTH] to [PIN_MAX_LENGTH] of them. */
fun isValidPin(pin: String): Boolean = pin.length in PIN_MIN_LENGTH..PIN_MAX_LENGTH && pin.all { it in '0'..'9' }

/**
 * The app's own PIN, for a phone with no screen lock. Only a salted PBKDF2 hash is kept; after [PIN_FREE_TRIES]
 * wrong tries each further wrong try doubles the wait before the next one, up to an hour.
 */
class AppPin(private val store: PinStore, private val clock: AppClock) {
    val isSet: Boolean get() = store.read() != null

    /** When the next try is allowed, or null when it is allowed now. */
    fun waitUntil(): Instant? = store.read()?.waitUntil?.takeIf { it.isAfter(clock.now()) }

    fun set(pin: String) {
        require(isValidPin(pin)) { "an app PIN is $PIN_MIN_LENGTH to $PIN_MAX_LENGTH digits" }
        val salt = ByteArray(SALT_BYTES).also { SecureRandom().nextBytes(it) }
        store.write(PinRecord(hash = hash(pin, salt), salt = encode(salt)))
    }

    fun clear() = store.write(null)

    fun check(pin: String): PinCheck {
        val record = store.read() ?: return PinCheck.Right
        waitUntil()?.let { return PinCheck.Wait(it) }
        val expected = record.hash.toByteArray()
        val given = hash(pin, Base64.getDecoder().decode(record.salt)).toByteArray()
        if (MessageDigest.isEqual(expected, given)) {
            keepTries(record.copy(wrongTries = 0, waitUntil = null))
            return PinCheck.Right
        }
        val tries = record.wrongTries + 1
        val over = tries - PIN_FREE_TRIES
        val wait = if (over > 0) waitAfter(over) else null
        keepTries(record.copy(wrongTries = tries, waitUntil = wait?.let { clock.now().plus(it) }))
        return if (wait != null) PinCheck.Wait(clock.now().plus(wait)) else PinCheck.Wrong(PIN_FREE_TRIES - tries)
    }

    /** Keeps the try count; one that cannot be saved is logged, and this try's answer still stands. */
    private fun keepTries(record: PinRecord) {
        try {
            store.write(record)
        } catch (e: IOException) {
            AppLog.error("the app PIN's try count could not be saved", e)
        }
    }

    private fun waitAfter(over: Int): Duration {
        val doubled = FIRST_WAIT.multipliedBy(1L shl (over - 1).coerceAtMost(MAX_SHIFT))
        return if (doubled > LONGEST_WAIT) LONGEST_WAIT else doubled
    }

    private fun hash(pin: String, salt: ByteArray): String {
        val spec = PBEKeySpec(pin.toCharArray(), salt, ITERATIONS, KEY_BITS)
        return encode(SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded)
    }

    private fun encode(bytes: ByteArray): String = Base64.getEncoder().encodeToString(bytes)

    private companion object {
        const val MAX_SHIFT = 10
    }
}
