package app.notesmcp.android.data.repository

/** Deletes everything downloaded or queued for the signed-in server. */
fun interface LocalDataWiper {
    suspend fun wipe()
}

/**
 * Signing out forgets the key and wipes the local database so two servers' data never mix (spec 5.3).
 * The wipe runs first: if it fails the key is kept and the user can try again, rather than leaving
 * one server's data behind a different sign-in.
 */
class SignOut(private val session: SessionRepository, private val wiper: LocalDataWiper) {
    suspend operator fun invoke() {
        wiper.wipe()
        session.forget()
    }
}
