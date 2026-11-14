package app.notesmcp.android

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.text.BasicText
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.sp

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        setContent { AppRoot() }
    }
}

@Composable
fun AppRoot(isDark: Boolean = isSystemInDarkTheme()) {
    val palette = paletteFor(isDark)
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color(palette.background))
            .safeDrawingPadding(),
        contentAlignment = Alignment.Center,
    ) {
        BasicText(
            text = "NotesMCP",
            style = TextStyle(color = Color(palette.ink), fontSize = 28.sp, fontWeight = FontWeight.SemiBold),
        )
    }
}

@Preview(showBackground = true)
@Composable
private fun AppRootPreview() {
    AppRoot(isDark = false)
}
