package io.github.preeyastumulu.jarvis.core

/** Something you asked for that takes a moment and can be stopped. */
interface Job {
    val isStopped: Boolean

    /** Safe to call from any thread. */
    fun stop(why: String)

    fun run(): Outcome
}

/** A question for the PC. Nothing on the phone is read or pressed for it. */
class Question(private val text: String, private val pc: Pc) : Job {
    @Volatile
    override var isStopped = false
        private set

    override fun stop(why: String) {
        isStopped = true
    }

    override fun run(): Outcome = try {
        Outcome(Outcome.Kind.DONE, pc.ask(text), 0)
    } catch (e: BrainError) {
        Outcome(Outcome.Kind.FAILED, e.message ?: "The PC stopped answering.", 0)
    }
}
