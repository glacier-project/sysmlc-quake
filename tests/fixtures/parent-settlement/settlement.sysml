package Settlement {
    private import ScalarValues::*;
    private import SI::*;
    calc def record { in value : Integer; return : Integer; }
    item def A; item def B; item def Refuse; item def Go; item def Inner;
    item def Shared; item def BJoin; item def Other; item def Begin; item def Kick; item def Notice { attribute value : Integer; }
    item def Stop { attribute id : Integer; attribute want : Integer; }

    state def Parallel {
        port own;
        attribute sequence : Integer := 0; attribute joining : Boolean := false;
        entry; then p;
        state p parallel {
            state r1 {
                exit assign sequence := record(sequence * 10 + 1);
                entry; then w; state w;
                transition first w accept A if record(10) == 10 then done;
                transition first w accept Shared if false then done;
                transition first w accept Refuse if record(10) == 11 then done;
                transition first w accept after 1 [s] then done;
            }
            state r2 {
                exit assign sequence := record(sequence * 10 + 2);
                entry; then w; state w;
                state intermediate;
                state sending { entry send new Kick() to own; }
                transition first w accept B then done;
                transition first w accept BJoin do assign joining := true then done;
                transition first w accept Go then intermediate;
                transition first intermediate then done;
                transition first w accept Begin then sending;
                transition first sending accept Kick then done;
            }
        }
        state stopped; state joined;
        transition first p if joining and sequence == 12 then joined;
        transition first p accept Shared if false then stopped;
        transition first p accept s : Stop if record(sequence + s.id) == s.want
            do send new Notice(value = s.id + 100) to own then stopped;
        transition first p accept Other if record(70) == 70 then stopped;
    }

    state def Nested {
        entry; then p;
        state p {
            entry; then sub;
            state sub {
                entry; then warm; state warm; state mid; state ready;
                transition first warm accept B then mid;
                transition first mid then ready;
                transition first ready accept A if record(40) == 40 then warm;
                transition first warm accept Go then outside;
            }
            state caught;
            transition first sub accept Inner if record(10) == 10 then caught;
        }
        state outside;
        transition first outside then p;
        state stopped;
        transition first p accept Stop if record(30) == 30 then stopped;
    }

    state def Independent {
        entry; then groupState;
        state groupState parallel {
            state area {
                entry; then w; state w; state ready;
                transition first w accept Go then ready;
            }
            state peer {
                entry; then w; state w; state spinning; state againState;
                transition first w accept Go then spinning;
                transition first spinning then againState;
                transition first againState then spinning;
            }
        }
        state stopped;
        transition first groupState.area accept Stop if record(30) == 30 then stopped;
        transition first groupState.peer accept Other if record(60) == 60 then stopped;
    }

    state def Cycle {
        entry; then p;
        state p {
            entry; then w; state w; state spinning; state againState;
            transition first w accept Go then spinning;
            transition first spinning then againState;
            transition first againState then spinning;
        }
        state stopped;
        transition first p accept Stop if record(30) == 30 then stopped;
    }

    state def Unrelated {
        attribute log : Integer := 0;
        entry; then g;
        state g parallel {
            state left {
                entry; then p;
                state p {
                    entry; then w; state w; state d;
                    transition first w accept B do assign log := log * 10 + 2 then d;
                }
                state halted;
                transition first p accept Stop if record(log) == 99 then halted;
            }
            state right {
                entry; then q; state q; state q2;
                transition first q accept Other do assign log := log * 10 + 3 then q2;
            }
        }
    }

    state def UnrelatedChain {
        attribute log : Integer := 0;
        entry; then g;
        state g parallel {
            state area {
                entry; then w; state w; state a1; state a2;
                transition first w accept Go then a1;
                transition first a1 do assign log := log * 10 + 1 then a2;
            }
            state peer {
                entry; then w; state w; state s1; state s2; state s3;
                transition first w accept Go then s1;
                transition first s1 do assign log := log * 10 + 5 then s2;
                transition first s2 do assign log := log * 10 + 6 then s3;
            }
        }
        state stopped;
        transition first g.area accept Stop if record(log) == 99 then stopped;
    }

    state def Change {
        attribute flag : Boolean := false;
        attribute log : Integer := 0;
        entry; then p;
        state p parallel {
            state r1 {
                entry; then w; state w; state seen;
                transition first w accept when flag do assign log := log + 5 then seen;
            }
            state r2 {
                entry; then w; state w; state d;
                transition first w accept B do assign flag := true then d;
            }
        }
        state stopped;
        transition first p accept Stop if record(log) == 99 then stopped;
    }

    state def ParentTimer {
        attribute log : Integer := 0;
        entry; then p;
        state p {
            entry; then w; state w; state d;
            transition first w accept B do assign log := log + 2 then d;
        }
        state timeout; state stopped;
        transition first p accept after 1 [s] then timeout;
        transition first p accept Stop if record(log) >= 0 then stopped;
    }

    state def MixedLow {
        attribute log : Integer := 0;
        entry; then p;
        state p parallel {
            state r1 {
                entry; then w; state w; state d;
                transition first w accept Shared if record(1) == 2 then d;
            }
            state r2 {
                entry; then w; state w; state d;
                transition first w accept B do assign log := log * 10 + 2 then d;
            }
        }
        state stopped; state other;
        transition first p accept Stop if record(log + 30) > 0 then stopped;
        transition first p accept Shared if record(log + 40) > 0 then other;
    }

    state def BusyOverlap {
        entry; then p;
        state p {
            entry; then w; state w; state v; state y; state z; state finished;
            transition first w accept B then v;
            transition first v then y;
            transition first y then z;
            transition first z then finished;
        }
        state stopped;
        transition first p accept Stop if record(30) == 99 then stopped;
    }
}
