package RegionExit {
    private import ScalarValues::*;
    calc def record { in value : Integer; return : Integer; }
    item def Stop { attribute code : Integer; }
    item def Halt; item def Go; item def Back; item def Next;
    item def Ping { attribute v : Integer; }

    state def Declared {
        attribute trace : Integer := 0;
        attribute leaf : Integer := 0;
        attribute seen : Integer := 0;
        attribute entered : Integer := 0;
        entry; then p;
        state p parallel {
            exit assign trace := record(trace * 10 + 5);
            state r1 {
                exit assign trace := record(trace * 10 + 2);
                entry; then a;
                state a { exit assign leaf := record(1); }
            }
            state r2 {
                exit assign trace := record(trace * 10 + 4);
                entry; then b;
                state b { exit assign leaf := record(3); }
            }
        }
        state q { entry assign entered := record(trace); }
        transition first p accept s : Stop if record(trace + s.code) == 0
            do assign seen := record(trace) then q;
    }

    state def Swapped {
        attribute trace : Integer := 0;
        attribute leaf : Integer := 0;
        attribute seen : Integer := 0;
        attribute entered : Integer := 0;
        entry; then p;
        state p parallel {
            exit assign trace := record(trace * 10 + 5);
            state r2 {
                exit assign trace := record(trace * 10 + 4);
                entry; then b;
                state b { exit assign leaf := record(3); }
            }
            state r1 {
                exit assign trace := record(trace * 10 + 2);
                entry; then a;
                state a { exit assign leaf := record(1); }
            }
        }
        state q { entry assign entered := record(trace); }
        transition first p accept s : Stop if record(trace + s.code) == 0
            do assign seen := record(trace) then q;
    }

    state def Renamed {
        attribute trace : Integer := 0;
        attribute leaf : Integer := 0;
        attribute seen : Integer := 0;
        attribute entered : Integer := 0;
        entry; then p;
        state p parallel {
            exit assign trace := record(trace * 10 + 5);
            state zeta {
                exit assign trace := record(trace * 10 + 2);
                entry; then za;
                state za { exit assign leaf := record(1); }
            }
            state alpha {
                exit assign trace := record(trace * 10 + 4);
                entry; then ab;
                state ab { exit assign leaf := record(3); }
            }
        }
        state q { entry assign entered := record(trace); }
        transition first p accept s : Stop if record(trace + s.code) == 0
            do assign seen := record(trace) then q;
    }

    state def Nested {
        attribute trace : Integer := 0;
        entry; then p;
        state p parallel {
            exit assign trace := record(trace * 10 + 9);
            state r1 {
                exit assign trace := record(trace * 10 + 6);
                entry; then n;
                state n parallel {
                    exit assign trace := record(trace * 10 + 5);
                    state n1 {
                        exit assign trace := record(trace * 10 + 2);
                        entry; then x;
                        state x { exit assign trace := record(trace * 10 + 1); }
                    }
                    state n2 {
                        exit assign trace := record(trace * 10 + 4);
                        entry; then y;
                        state y { exit assign trace := record(trace * 10 + 3); }
                    }
                }
                state c;
                transition first n accept Go then c;
            }
            state r2 {
                exit assign trace := record(trace * 10 + 8);
                entry; then b;
                state b { exit assign trace := record(trace * 10 + 7); }
            }
        }
        state q;
        transition first p accept Halt then q;
    }

    state def Completion {
        attribute trace : Integer := 0;
        attribute seen : Integer := 0;
        entry; then p;
        state p parallel {
            exit assign trace := record(trace * 10 + 7);
            state r1 {
                exit assign trace := record(trace * 10 + 2);
                entry; then a;
                state a { exit assign trace := record(trace * 10 + 1); }
            }
            state r2 {
                exit assign trace := record(trace * 10 + 4);
                entry; then b;
                state b { exit assign trace := record(trace * 10 + 3); }
                transition first b accept Go then done;
            }
            state r3 {
                exit assign trace := record(trace * 10 + 6);
                entry; then c;
                state c { exit assign trace := record(trace * 10 + 5); }
            }
        }
        state q { entry assign trace := record(0); }
        transition first p accept Halt if record(trace) >= 0
            do assign seen := record(trace) then q;
        transition first q accept Back then p;
    }

    state def Sends {
        attribute seen : Integer := 0;
        port own;
        entry; then p;
        state p parallel {
            state r1 {
                exit send new Ping(v = 2) to own;
                entry; then a;
                state a;
            }
            state r2 {
                exit send new Ping(v = 4) to own;
                entry; then b;
                state b;
            }
        }
        state q; state q2; state q3;
        transition first p accept Halt then q;
        transition first q accept pg : Ping do assign seen := record(pg.v) then q2;
        transition first q2 accept pg : Ping do assign seen := record(pg.v) then q3;
    }

    state def Escape {
        attribute trace : Integer := 0;
        attribute seen : Integer := 0;
        entry; then p;
        state p parallel {
            exit assign trace := record(trace * 10 + 6);
            state r1 {
                exit assign trace := record(trace * 10 + 4);
                entry; then a;
                state a { exit assign trace := record(trace * 10 + 3); }
                state a2;
                transition first a accept Next
                    do assign seen := record(trace) then a2;
            }
            state r2 {
                exit assign trace := record(trace * 10 + 5);
                entry; then b;
                state b {
                    exit assign trace := record(trace * 10 + 2);
                    entry; then bb;
                    state bb { exit assign trace := record(trace * 10 + 1); }
                }
                transition first b accept Halt
                    do assign seen := record(trace) then q;
            }
        }
        state q;
    }

    state def Chain {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry; then a;
            state a { exit assign trace := record(trace * 10 + 1); }
        }
        state t { entry assign trace := record(trace); }
        transition first c.a accept Halt
            do assign trace := record(trace * 10 + 3) then t;
    }
}
