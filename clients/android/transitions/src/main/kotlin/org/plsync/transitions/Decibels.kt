package org.plsync.transitions

import kotlin.math.log10
import kotlin.math.pow

/** What we call silence when there is nothing to measure. */
internal const val NOTHING_DB = -120f

internal fun powerToDb(power: Double): Float =
    if (power < 1e-12) NOTHING_DB else (10 * log10(power)).toFloat()

internal fun dbToPower(db: Float): Double = 10.0.pow(db / 10.0)

internal fun dbToGain(db: Float): Float = 10.0.pow(db / 20.0).toFloat()

internal fun gainToDb(gain: Float): Float = powerToDb(gain.toDouble() * gain)
