package app.notesmcp.android.ui.designsystem

import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.SnapSpec
import androidx.compose.animation.core.TweenSpec
import app.notesmcp.android.ui.designsystem.tokens.Motion
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MotionTest {
    @Test
    fun `the three durations are 120 180 and 240 and none passes the interaction limit`() {
        assertEquals(listOf(120, 180, 240), listOf(Motion.FAST, Motion.BASE, Motion.SLOW))
        assertTrue(listOf(Motion.FAST, Motion.BASE, Motion.SLOW).all { it <= Motion.MAX_INTERACTION })
    }

    @Test
    fun `there is one easing curve and it is the design's`() {
        assertEquals(CubicBezierEasing(0.2f, 0.8f, 0.2f, 1f), Motion.easing)
    }

    @Test
    fun `feedback keeps its tween however motion is set`() {
        val spec = Motion.feedback<Float>()
        assertTrue(spec is TweenSpec)
        assertEquals(Motion.FAST, (spec as TweenSpec).durationMillis)
    }

    @Test
    fun `movement snaps when animations are removed and tweens otherwise`() {
        assertTrue(Motion.movement<Float>(reduced = true) is SnapSpec)
        val spec = Motion.movement<Float>(Motion.SLOW, reduced = false)
        assertTrue(spec is TweenSpec)
        assertEquals(Motion.SLOW, (spec as TweenSpec).durationMillis)
    }
}
