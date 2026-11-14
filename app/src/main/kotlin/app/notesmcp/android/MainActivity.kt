package app.notesmcp.android

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.navigation.AppRoot

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        val container = (application as NotesApp).container
        setContent { AppTheme { AppRoot(container) } }
    }
}
