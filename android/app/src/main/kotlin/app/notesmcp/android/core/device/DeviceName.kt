package app.notesmcp.android.core.device

import android.content.Context
import android.os.Build
import android.provider.Settings

/** The longest name the server keeps for a phone. */
private const val NAME_MAX = 60

/** What this phone is called in its own settings, or its maker and model; the web lists connected phones by it. */
fun deviceName(context: Context): String =
    phoneName(
        Settings.Global.getString(context.contentResolver, Settings.Global.DEVICE_NAME),
        Build.MANUFACTURER,
        Build.MODEL
    )

internal fun phoneName(own: String?, maker: String, model: String): String {
    val named = own?.trim().orEmpty()
    val built = if (model.startsWith(maker, ignoreCase = true)) model else "$maker $model"
    return named.ifEmpty { built.trim().replaceFirstChar { it.uppercase() } }.take(NAME_MAX).trim()
}
