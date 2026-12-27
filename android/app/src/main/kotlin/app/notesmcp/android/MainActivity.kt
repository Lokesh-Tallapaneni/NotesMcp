package app.notesmcp.android

import android.content.Intent
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import app.notesmcp.android.core.lock.BiometricGate
import app.notesmcp.android.core.lock.PinCheck
import app.notesmcp.android.core.logging.AppLog
import app.notesmcp.android.core.settings.appLocked
import app.notesmcp.android.data.reminder.EXTRA_ACCOUNT
import app.notesmcp.android.di.SharedDraft
import app.notesmcp.android.di.ToOpen
import app.notesmcp.android.di.isReadyAdmin
import app.notesmcp.android.domain.link.DeepLink
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.lock.LockGate
import app.notesmcp.android.ui.lock.LockMode
import app.notesmcp.android.ui.lock.LockScreen
import app.notesmcp.android.ui.navigation.AppRoot
import java.io.IOException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.conflate
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private const val MAX_SHARED_TEXT = 2000

/** A burst of chat changes reads the badge once. */
private const val BADGE_SETTLE_MS = 1_000L

class MainActivity : FragmentActivity() {
    private val container get() = (application as NotesApp).container

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) handle(intent)
        hideFromRecentsWhileLocked()
        setContent {
            val wallpaper by container.settings.wallpaperColors.collectAsStateWithLifecycle()
            val palette by container.settings.palette.collectAsStateWithLifecycle()
            val black by container.settings.blackWhenDark.collectAsStateWithLifecycle()
            AppTheme(palette = palette, wallpaperColors = wallpaper, blackWhenDark = black) {
                val locked by container.appLock.locked.collectAsStateWithLifecycle()
                LockGate(locked, lockScreen = {
                    val mode = remember(locked) { lockMode() }
                    LockScreen(mode, onUnlock = ::askToUnlock, onCheckPin = ::checkPin, onSetPin = ::setPin)
                }, app = { AppRoot(container) })
            }
        }
    }

    override fun onStart() {
        super.onStart()
        container.appLock.onForeground()
        if (container.appLock.locked.value) askToUnlock()
    }

    override fun onStop() {
        container.appLock.onBackground()
        // The live stream ends here; an agent still answering is checked again in a minute, not in 15.
        if (container.accounts.all().any { it.isReadyAdmin }) {
            lifecycleScope.launch { container.agentChatScheduler.soon() }
        }
        super.onStop()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    /** With the lock on, the recent-apps picture and screenshots show nothing of the app. */
    private fun hideFromRecentsWhileLocked() {
        lifecycleScope.launch {
            // The Agents badge counts messages waiting for approval; chat changes read it again.
            // Only the open account keeps a live stream; the others are checked in the background.
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                container.accounts.open.collectLatest { open ->
                    open.live.start()
                    try {
                        open.live.chatChanges().conflate().collect {
                            open.sync.counts.refresh()
                            delay(BADGE_SETTLE_MS)
                        }
                    } finally {
                        open.live.stop()
                    }
                }
            }
        }
        lifecycleScope.launch {
            container.settings.appLocked().collect { on ->
                if (on) {
                    window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
                } else {
                    window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
                }
            }
        }
    }

    private fun lockMode(): LockMode = when {
        BiometricGate.canAuthenticate(this) -> LockMode.SCREEN_LOCK
        container.appPin.isSet -> LockMode.ENTER_PIN
        else -> LockMode.SET_PIN
    }

    private fun askToUnlock() {
        if (BiometricGate.canAuthenticate(this)) {
            BiometricGate.authenticate(this, getString(R.string.lock_prompt_title)) { container.appLock.unlock() }
            return
        }
        // No screen lock: the lock screen asks for the app PIN, or asks to choose one when the key runs agents.
        if (container.appPin.isSet || container.settings.lockRequired.value) return
        // Otherwise the phone lost its screen lock: open the app and turn the lock off rather than lock the user out.
        container.settings.setLockEnabled(false)
        container.appLock.onSettingChanged()
    }

    /** Hashing the PIN takes a moment, so it runs off the main thread. */
    private suspend fun checkPin(pin: String): PinCheck {
        val check = withContext(Dispatchers.Default) { container.appPin.check(pin) }
        if (check == PinCheck.Right) container.appLock.unlock()
        return check
    }

    private fun setPin(pin: String) {
        try {
            container.appPin.set(pin)
        } catch (e: IOException) {
            // Not kept: the lock stays, so the app never opens on a PIN it would not know after a restart.
            AppLog.error("the app PIN could not be saved", e)
            return
        }
        container.appLock.unlock()
    }

    /**
     * Text shared from another app and the "New item" shortcut open the quick-add sheet; a `notesmcp://` link (also
     * what a reminder carries) opens an item or fills in Connect. Shared text and links are untrusted.
     */
    private fun handle(intent: Intent?) {
        when (intent?.action) {
            Intent.ACTION_SEND -> sharedTextOf(intent)?.let { container.sharedText.value = SharedDraft(it) }
            ACTION_NEW_ITEM -> container.sharedText.value = SharedDraft("")
            Intent.ACTION_VIEW -> when (val link = DeepLink.parse(intent.dataString)) {
                is DeepLink.Item -> container.openItem.value = ToOpen(link.id, accountOf(intent))
                is DeepLink.Chat -> container.openChat.value = ToOpen(link.id, accountOf(intent))
                is DeepLink.Run -> container.openRun.value = ToOpen(link.id, accountOf(intent))
                is DeepLink.Go -> container.openScreen.value = link.screen
                is DeepLink.Connect -> container.connectLink.value = link
                null -> AppLog.warn("refused a link that is not an item or connect link")
            }
        }
    }

    /** The account a notification is about, opened first; null for a plain link or one that was signed out. */
    private fun accountOf(intent: Intent): String? {
        val id = intent.getStringExtra(EXTRA_ACCOUNT)?.takeIf { container.accounts.saved(it) != null } ?: return null
        container.accounts.switchTo(id)
        return id
    }

    private fun sharedTextOf(intent: Intent): String? {
        if (intent.type != "text/plain") return null
        return intent.getStringExtra(Intent.EXTRA_TEXT)?.trim().orEmpty().take(MAX_SHARED_TEXT).ifEmpty { null }
    }

    companion object {
        const val ACTION_NEW_ITEM = "app.notesmcp.android.action.NEW_ITEM"
    }
}
