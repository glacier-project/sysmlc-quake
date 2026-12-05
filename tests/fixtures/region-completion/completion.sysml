package RegionCompletion {
    private import ScalarValues::*;
    private import SI::*;

    item def Reading { attribute value : Integer; }

    state def Machine {
        attribute sequence : Integer := 0;
        attribute visits : Integer := 0;
        port outputPort;
        entry; then working;
        state working parallel {
            entry action {
                assign sequence := 0;
                assign visits := visits + 1;
            }
            state outer {
                entry; then nested;
                exit action {
                    assign sequence := sequence * 10 + 3;
                    send new Reading(sequence) to outputPort;
                }
                state nested parallel {
                    state zFirst {
                        entry; then wait;
                        exit assign sequence := sequence * 10 + 1;
                        state wait;
                        transition first wait accept after 0.002 [s] then done;
                    }
                    state aSecond {
                        entry; then wait;
                        exit assign sequence := sequence * 10 + 2;
                        state wait;
                        transition first wait accept after 0.001 [s] then done;
                    }
                }
                transition first nested if sequence == 21 then done;
            }
            state sibling {
                entry; then wait;
                exit assign sequence := sequence * 10 + 4;
                state wait;
                transition first wait accept after 0.003 [s] then done;
            }
        }
        state idle;
        transition first working if sequence == 2134 then idle;
        transition first idle accept after 0.001 [s] if visits < 2 then working;
    }

    part def Device { port outputPort; exhibit state : Machine; }
    part system { part device : Device; }
}
