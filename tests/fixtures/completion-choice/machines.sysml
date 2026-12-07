package CompletionChoice {
    private import ScalarValues::*;
    private import SI::*;
    item def Restart;

    state def Machine {
        attribute ready : Boolean := false;
        attribute preferred : Boolean := false;
        entry; then p;
        state p parallel {
            state worker {
                entry; then q;
                state q {
                    entry; then a;
                    state a;
                    transition first a accept after 1 [s] then done;
                }
                state firstChoice;
                state secondChoice;
                transition first q if preferred then firstChoice;
                transition first q if ready then secondChoice;
                transition first q accept Restart then q;
            }
            state writer {
                entry; then waiting;
                state waiting;
                state wrote;
                transition first waiting accept after 2 [s]
                    do assign ready := true then wrote;
            }
        }
    }

    state def ParallelChoice {
        attribute ready : Boolean := false;
        attribute exits : Integer := 0;
        entry; then q;
        state q parallel {
            state early {
                exit assign exits := exits + 1;
                entry; then a;
                state a;
                transition first a accept after 1 [s] then done;
            }
            state late {
                exit assign exits := exits + 1;
                entry; then b;
                state b;
                transition first b accept after 2 [s] then done;
            }
        }
        state joined;
        transition first q if ready and exits == 2 then joined;
        transition first q accept Restart then q;
    }
}
