package app.notesmcp.android

import android.content.Intent
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.getValue
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import app.notesmcp.android.core.lock.BiometricGate
import app.notesmcp.android.core.logging.AppLog
import app.notesmcp.android.domain.link.DeepLink
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.lock.LockGate
import app.notesmcp.android.ui.lock.LockScreen
import app.notesmcp.android.ui.navigation.AppRoot
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.conflate
import kotlinx.coroutines.launch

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
                LockGate(locked, lockScreen = { LockScreen(onUnlock = ::askToUnlock) }, app = { AppRoot(container) })
            }
        }
    }

    override fun onStart() {
        super.onStart()
        container.appLock.onForeground()
        container.live.start()
        if (container.appLock.locked.value) askToUnlock()
    }

    override fun onStop() {
        container.appLock.onBackground()
        container.live.stop()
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
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                container.live.chatChanges().conflate().collect {
                    container.sync.counts.refresh()
                    delay(BADGE_SETTLE_MS)
                }
            }
        }
        lifecycleScope.launch {
            container.settings.lockEnabled.collect { on ->
                if (on) {
                    window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
                } else {
                    window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
                }
            }
        }
    }

    private fun askToUnlock() {
        if (!BiometricGate.canAuthenticate(this)) {
            // The phone no longer has a screen lock: open the app and turn the lock off rather than lock the user out.
            container.settings.setLockEnabled(false)
            container.appLock.onSettingChanged()
            return
        }
        BiometricGate.authenticate(this, getString(R.string.lock_prompt_title)) { container.appLock.unlock() }
    }

    /**
     * Text shared from another app and the "New item" shortcut open the quick-add sheet; a `notesmcp://` link (also
     * what a reminder carries) opens an item or fills in Connect. Shared text and links are untrusted.
     */
    private fun handle(intent: Intent?) {
        when (intent?.action) {
            Intent.ACTION_SEND -> sharedTextOf(intent)?.let { container.sharedText.value = it }
            ACTION_NEW_ITEM -> container.sharedText.value = ""
            Intent.ACTION_VIEW -> when (val link = DeepLink.parse(intent.dataString)) {
                is DeepLink.Item -> container.openItem.value = link.id
                is DeepLink.Chat -> container.openChat.value = link.id
                is DeepLink.Go -> container.openScreen.value = link.screen
                is DeepLink.Connect -> container.connectLink.value = link
                null -> AppLog.warn("refused a link that is not an item or connect link")
            }
        }
    }

    private fun sharedTextOf(intent: Intent): String? {
        if (intent.type != "text/plain") return null
        return intent.getStringExtra(Intent.EXTRA_TEXT)?.trim().orEmpty().take(MAX_SHARED_TEXT).ifEmpty { null }
    }

    companion object {
        const val ACTION_NEW_ITEM = "app.notesmcp.android.action.NEW_ITEM"
    }
}
