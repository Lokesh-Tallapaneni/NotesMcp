package app.notesmcp.android

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.navigation.AppRoot

private const val MAX_SHARED_TEXT = 2000

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        val container = (application as NotesApp).container
        if (savedInstanceState == null) handle(intent)
        setContent { AppTheme { AppRoot(container) } }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    /** Text shared from another app and the "New item" shortcut open the quick-add sheet. Shared text is untrusted. */
    private fun handle(intent: Intent?) {
        val container = (application as NotesApp).container
        when (intent?.action) {
            Intent.ACTION_SEND -> sharedTextOf(intent)?.let { container.sharedText.value = it }
            ACTION_NEW_ITEM -> container.sharedText.value = ""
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
