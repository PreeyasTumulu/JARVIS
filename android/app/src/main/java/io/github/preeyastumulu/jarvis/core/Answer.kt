package io.github.preeyastumulu.jarvis.core

import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/** Something one thread waits for and another gives: a tap on Yes, a spoken reply, the end of a
 *  gesture. Only the first answer counts. */
class Answer<T> {
    private val given = CountDownLatch(1)
    private var value: T? = null

    @Synchronized
    fun give(answer: T?) {
        if (given.count == 0L) return
        value = answer
        given.countDown()
    }

    /** Ends the wait with nothing. */
    fun cancel() = give(null)

    /** Null when nobody answered in time, the wait was cancelled, or the thread was stopped. */
    fun await(millis: Long): T? = try {
        if (given.await(millis, TimeUnit.MILLISECONDS)) value else null
    } catch (_: InterruptedException) {
        null
    }
}
