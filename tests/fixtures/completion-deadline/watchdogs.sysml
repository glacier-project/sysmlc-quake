package Watch {
    private import ScalarValues::*; private import SI::*;
    item def Stop;
    state def Multi {
        attribute finish : Boolean := true;
        attribute firstEnabled : Boolean := true;
        entry; then q;
        state q {
            entry; then a;
            state a;
            transition first a accept after 0.001 [s] then done;
        }
        state firstTimeout; state secondTimeout; state joined;
        transition first q accept after 0.001 [s] if firstEnabled then firstTimeout;
        transition first q accept after 0.001 [s] then secondTimeout;
        transition first q if finish then joined;
    }
    state def Held {
        entry; then outer;
        state outer {
            entry; then q;
            state q {
                entry; then a;
                state a;
                transition first a accept after 0.001 [s] then done;
            }
            state timed; state joined;
            transition first q accept after 0.001 [s] then timed;
            transition first q then joined;
        }
        state stopped;
        transition first outer accept Stop if false then stopped;
    }
    state def Peer {
        entry; then p;
        state p parallel {
            state left {
                entry; then q;
                state q {
                    entry; then a;
                    state a;
                    transition first a accept after 0.001 [s] then done;
                }
                state timed; state joined;
                transition first q accept after 0.001 [s] then timed;
                transition first q then joined;
            }
            state right {
                entry; then work;
                state work {
                    entry; then b;
                    state b; state ready;
                    transition first b accept after 0.001 [s] then ready;
                }
                state stopped;
                transition first work accept Stop if false then stopped;
            }
        }
    }
}
