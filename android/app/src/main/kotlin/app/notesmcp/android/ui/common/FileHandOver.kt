package app.notesmcp.android.ui.common

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.widget.Toast
import androidx.core.content.FileProvider
import app.notesmcp.android.R
import java.io.File

/** Hands [file] to another app read-only, through a content:// grant; never a file:// path. */
fun handOver(context: Context, file: File, mime: String, action: String) {
    val uri = FileProvider.getUriForFile(context, context.packageName + PROVIDER_SUFFIX, file)
    val intent = Intent(action).apply {
        if (action == Intent.ACTION_SEND) {
            type = mime
            putExtra(Intent.EXTRA_STREAM, uri)
        } else {
            setDataAndType(uri, mime)
        }
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }
    try {
        context.startActivity(Intent.createChooser(intent, null))
    } catch (_: ActivityNotFoundException) {
        Toast.makeText(context, R.string.attachment_no_app, Toast.LENGTH_LONG).show()
    }
}

private const val PROVIDER_SUFFIX = ".files"
