package app.notesmcp.android.ui.feature.connect

import android.content.Context
import app.notesmcp.android.domain.link.DeepLink
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning

/** What scanning a QR code on the Connect screen came to. */
sealed interface ScanResult {
    /** A NotesMCP connect link: fills in the address and key; it never connects by itself. */
    data class Link(val address: String?, val key: String?) : ScanResult

    /** A code was read but it is not a NotesMCP connect link. */
    data object NotOurs : ScanResult

    /** The scanner could not run (no Google Play services, or the person cancelled). */
    data object Unavailable : ScanResult
}

/** Reads the text a code carries: only a `notesmcp://connect` link is accepted (links are untrusted input). */
fun interpretScan(text: String?): ScanResult = when (val link = DeepLink.parse(text)) {
    is DeepLink.Connect -> ScanResult.Link(link.address, link.key)
    else -> ScanResult.NotOurs
}

/** Opens Google's code scanner (no camera permission needed) and reports what it read. */
fun startQrScan(context: Context, onResult: (ScanResult) -> Unit) {
    val options = GmsBarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).build()
    GmsBarcodeScanning.getClient(context, options).startScan()
        .addOnSuccessListener { onResult(interpretScan(it.rawValue)) }
        .addOnFailureListener { onResult(ScanResult.Unavailable) }
}
