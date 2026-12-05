package EntryTimer {
    private import SI::*;
    state def Machine parallel {
        attribute delay : ISQ::DurationValue := 0.002 [s];
        attribute shortDelay : ISQ::DurationValue := 0.001 [s];
        state zFirst {
            entry; then active;
            state active { do assign delay := shortDelay; }
        }
        state aSecond {
            entry; then waiting;
            state waiting;
            state fired;
            transition first waiting accept after delay then fired;
        }
    }
}
