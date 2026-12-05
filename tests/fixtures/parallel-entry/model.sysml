package ParallelEntry {
    private import ScalarValues::*;
    private import SI::*;

    item def Reading { attribute value : Integer; }

    state def Machine {
        attribute sequence : Integer := 0;
        attribute visits : Integer := 0;
        attribute captured : Integer := 0;
        port p;
        entry; then working;
        state working parallel {
            state zFirst {
                entry assign sequence := 0;
                then nested;
                do action {
                    assign sequence := sequence + 1;
                    assign visits := visits + 1;
                }
                state nested parallel {
                    state zInner {
                        entry assign sequence := sequence * 10 + 3;
                        then active;
                        state active {
                            entry assign sequence := sequence * 10 + 5;
                        }
                        state monitoring;
                        transition first active then monitoring;
                    }
                    state aInner {
                        entry assign sequence := sequence * 10 + 4;
                        then active;
                        state active {
                            do assign sequence := sequence * 10 + 6;
                        }
                    }
                }
            }
            state aSecond {
                entry assign sequence := sequence * 10 + 2;
                then active;
                state active {
                    entry send new Reading(sequence) to p;
                    do assign captured := sequence;
                }
                state ticking;
                state elapsed;
                transition first active accept after 0.001 [s] then ticking;
                transition first ticking then elapsed;
            }
        }
        state idle;
        transition first working accept after 0.002 [s] then idle;
        transition first idle accept after 0.001 [s] if visits < 2 then working;
    }
    part def Device { port p; exhibit state : Machine; }
    part system { part device : Device; }
}
