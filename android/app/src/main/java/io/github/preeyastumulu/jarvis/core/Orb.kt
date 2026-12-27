package io.github.preeyastumulu.jarvis.core

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sign
import kotlin.math.sin
import kotlin.math.sqrt

/** How one state arranges and colours the dots. The three weights add up to 1. */
enum class OrbState(
    val sphere: Double,
    val orbits: Double,
    val ring: Double,
    val color: Int,
    val spin: Double,
    val size: Double,
) {
    IDLE(1.0, 0.0, 0.0, 0x96A0C8, 0.35, 0.72),
    LISTENING(1.0, 0.0, 0.0, 0x62D6FF, 0.9, 0.70),
    THINKING(0.0, 1.0, 0.0, 0xB098FF, 0.6, 0.90),
    WORKING(0.0, 1.0, 0.0, 0x5CE1BE, 1.4, 0.90),
    CONFIRM(0.0, 0.0, 1.0, 0xFFBE5C, 0.5, 0.84),
    SPEAKING(1.0, 0.0, 0.0, 0x78EBAA, 0.7, 0.76),
    ERROR(1.0, 0.0, 0.0, 0xFF7070, 0.2, 0.72),
}

/** x and y run from -1 to 1 (down is positive), size is a share of the orb's box. */
class Dot(val x: Double, val y: Double, val z: Double, val size: Double, val alpha: Double)

/**
 * The orb: 96 dots that say what Jarvis is doing by how they are arranged. A sphere at rest and
 * while listening, three crossing orbits while thinking, one ring while waiting for your yes.
 * The same numbers as the PC's notch (src/jarvis/notch/orb.py); docs/ORB.md has the recipe.
 */
class Orb(start: OrbState = OrbState.IDLE) {
    var state = start
        private set
    var level = 0.0
        private set
    private var t = 0.0
    private var angle = 0.0
    private var shake = 0.0
    private var sphere = start.sphere
    private var orbits = start.orbits
    private var ring = start.ring
    private var spin = start.spin
    private var size = start.size
    private var red = part(start.color, 16)
    private var green = part(start.color, 8)
    private var blue = part(start.color, 0)

    /** The colour now, as 0xRRGGBB. */
    val color: Int
        get() = (red.roundToInt() shl 16) or (green.roundToInt() shl 8) or blue.roundToInt()

    val weights: Triple<Double, Double, Double>
        get() = Triple(sphere, orbits, ring)

    fun step(seconds: Double, next: OrbState, voice: Double = 0.0) {
        val dt = seconds.coerceIn(0.0, 0.1) // a stalled frame must not throw the dots about
        if (next == OrbState.ERROR && state != OrbState.ERROR) shake = 1.0
        state = next
        val loud = voice.coerceIn(0.0, 1.0)
        // Quick to swell, slow to settle: it follows a voice without flickering.
        level = towards(level, loud, dt, if (loud > level) 18.0 else 6.0)
        sphere = towards(sphere, next.sphere, dt, 7.0)
        orbits = towards(orbits, next.orbits, dt, 7.0)
        ring = towards(ring, next.ring, dt, 7.0)
        red = towards(red, part(next.color, 16), dt, 8.0)
        green = towards(green, part(next.color, 8), dt, 8.0)
        blue = towards(blue, part(next.color, 0), dt, 8.0)
        spin = towards(spin, next.spin + level * 2, dt, 6.0)
        size = towards(size, next.size, dt, 7.0)
        shake = towards(shake, 0.0, dt, 5.0)
        angle = (angle + spin * dt) % TURN
        t += dt
    }

    /** The dots back to front, so drawing them in order looks solid. */
    fun dots(): List<Dot> {
        val cosA = cos(angle)
        val sinA = sin(angle)
        val cosT = cos(TILT)
        val sinT = sin(TILT)
        val grow = size * (1 + level * 0.22)
        val offset = sin(t * 46) * 0.10 * shake
        val floor = 0.16 + 0.24 * orbits // thin orbits need more light than a full sphere
        val placed = ArrayList<Dot>(DOTS)
        for (i in 0 until DOTS) {
            var x = 0.0
            var y = 0.0
            var z = 0.0
            var fade = 1.0
            if (sphere > 0.001) {
                val h = 1 - 2 * (i + 0.5) / DOTS
                val r = sqrt(max(0.0, 1 - h * h))
                val px = cos(i * GOLDEN) * r
                val pz = sin(i * GOLDEN) * r
                val sx = px * cosA + pz * sinA
                val sz = pz * cosA - px * sinA
                var ripple = 1 + level * 0.10 * sin(t * 11 + i * 1.7)
                if (state == OrbState.SPEAKING) ripple += (0.05 + level * 0.12) * sin(t * 7 - h * 4)
                x += sx * ripple * sphere
                y += (h * cosT - sz * sinT) * ripple * sphere
                z += (h * sinT + sz * cosT) * sphere
            }
            if (orbits > 0.001) {
                val track = i % SPEEDS.size
                val place = (i / SPEEDS.size).toDouble() / (DOTS / SPEEDS.size)
                val a = t * SPEEDS[track] - place * TURN * 0.8 * sign(SPEEDS[track])
                val ex = cos(a)
                val ey = -sin(a) * sin(LEAN)
                val turn = track * TURN / 6
                x += (ex * cos(turn) - ey * sin(turn)) * orbits
                y += (ex * sin(turn) + ey * cos(turn)) * orbits
                z += sin(a) * cos(LEAN) * orbits
                fade -= orbits * 0.85 * place
            }
            if (ring > 0.001) {
                val a = i.toDouble() / DOTS * TURN
                val r = 0.94 + 0.06 * sin(t * 3)
                x += cos(a) * r * ring
                y += sin(a) * r * ring
                if (i % RING_STEP != 0) fade -= ring
            }
            fade = max(0.0, fade)
            var depth = min(1.0, max(0.0, (z + 1) / 2)) // 0 at the back, 1 in front
            depth += (0.75 - depth) * ring // a flat ring has no back
            placed += Dot(
                x * grow + offset,
                y * grow,
                z,
                0.016 + 0.030 * depth * (0.55 + 0.45 * fade),
                (floor + (1 - floor) * depth) * fade,
            )
        }
        placed.sortBy { it.z }
        return placed
    }

    companion object {
        const val DOTS = 96
        const val RING_STEP = 4
        private const val TURN = 2 * PI
        private const val TILT = 0.42
        private const val LEAN = 0.36
        private val GOLDEN = PI * (3 - sqrt(5.0))
        private val SPEEDS = doubleArrayOf(2.6, -2.1, 3.1)

        private fun part(color: Int, shift: Int) = ((color shr shift) and 0xFF).toDouble()

        /** Move a share of the way each frame, the same at any frame rate. */
        private fun towards(now: Double, target: Double, dt: Double, speed: Double): Double {
            val next = target + (now - target) * exp(-speed * dt)
            return if (abs(next - target) < 1e-9) target else next
        }
    }
}
