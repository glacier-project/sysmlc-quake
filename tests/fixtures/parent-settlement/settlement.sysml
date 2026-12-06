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
                transition first w accept Kick then spinning;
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
        attribute started : Boolean := false;
        entry; then g;
        state g parallel {
            state area {
                entry; then w; state w; state a1; state a2;
                transition first w accept Go do assign started := true then a1;
                transition first a1 do assign log := log * 10 + 1 then a2;
            }
            state peer {
                entry; then w; state w; state s1; state s2; state s3;
                transition first w accept when started then s1;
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
    item def X; item def C; item def Halt; item def Quit; item def Mix;
    item def Kill; item def Reset;

    state def Asym {
        attribute log : Integer := 0;
        entry; then p;
        state p parallel {
            state r1 {
                entry; then w; state w; state c1; state c2; state c3; state c4;
                transition first w accept X then c1;
                transition first c1 then c2;
                transition first c2 then c3;
                transition first c3 then c4;
            }
            state r2 {
                entry; then z; state z; state zd;
                transition first z accept Mix if record(1) == 2 then zd;
            }
        }
        state stopped; state other;
        transition first p.r2.z accept Reset then p;
        transition first p accept Kill if record(log + 30) == 99 then stopped;
        transition first p accept Mix if record(log + 40) == 99 then other;
    }

    // A bypassed Kill must stay ordinary when a later scan of its tag no
    // longer sees the consumed Mix competitor.
    state def Persist {
        attribute log : Integer := 0;
        attribute flag : Boolean := false;
        entry; then g;
        state g parallel {
            state left {
                entry; then p;
                state p parallel {
                    state r1 {
                        entry; then w; state w; state d;
                        transition first w accept C do assign log := log * 10 + 2 then d;
                    }
                    state r2 {
                        entry; then z; state z; state zd;
                        transition first z accept Mix if record(1) == 2 then zd;
                    }
                }
                state halted; state other;
                transition first p accept Mix if record(log + 40) == 99 then other;
                transition first p accept Kill if record(log + 30) == 99 then halted;
            }
            state right {
                entry; then q;
                state q {
                    entry; then u; state u; state u1; state u2;
                    transition first u accept when flag then u1;
                    transition first u1 then u2;
                }
                state qdone;
                transition first q accept Halt if record(log + 50) == 99 then qdone;
            }
            state setter {
                entry; then s; state s; state s2;
                transition first s accept X do assign flag := true then s2;
            }
        }
    }

    // A later busy slot at g can keep an unrelated tie at q unadmitted.
    state def Missed {
        attribute log : Integer := 0;
        entry; then g;
        state g parallel {
            state left {
                entry; then p;
                state p {
                    entry; then w; state w; state c1; state c2; state c3; state c4;
                    transition first w accept X then c1;
                    transition first c1 then c2;
                    transition first c2 then c3;
                    transition first c3 then c4;
                }
                state pdone;
                transition first p accept Kill if record(log + 30) == 99 then pdone;
            }
            state right {
                entry; then q;
                state q {
                    entry; then v; state v; state vd;
                    transition first v accept C do assign log := log * 10 + 2 then vd;
                }
                state qdone;
                transition first q accept Halt if record(log + 50) == 99 then qdone;
            }
        }
        state gdone;
        transition first g accept Quit if record(log + 70) == 99 then gdone;
    }
    item def E;

    state def TickMissed {
        attribute log : Integer := 0;
        entry; then g;
        state g parallel {
            state left {
                entry; then p;
                state p {
                    entry; then w; state w; state c1; state c2; state c3; state c4;
                    transition first w accept X then c1;
                    transition first c1 then c2;
                    transition first c2 then c3;
                    transition first c3 then c4;
                }
            }
            state right {
                entry; then q;
                state q {
                    entry; then v; state v; state vd;
                    transition first v accept C do assign log := log * 10 + 2 then vd;
                }
                state qdone;
                transition first q accept Halt if record(log + 50) == 99 then qdone;
            }
            state clock {
                entry; then t0; state t0; state t1; state t2; state gone;
                transition first t0 accept E then gone;
                transition first t0 accept after 1 [s] then t1;
                transition first t0 accept after 1 [s] then t2;
            }
        }
        state gdone;
        transition first g accept Quit if record(log + 70) == 99 then gdone;
    }

    // The same with a single timer: one stale tick at the queue front.
    state def OneTickMissed {
        attribute log : Integer := 0;
        entry; then g;
        state g parallel {
            state left {
                entry; then p;
                state p {
                    entry; then w; state w; state c1; state c2; state c3; state c4;
                    transition first w accept X then c1;
                    transition first c1 then c2;
                    transition first c2 then c3;
                    transition first c3 then c4;
                }
            }
            state right {
                entry; then q;
                state q {
                    entry; then v; state v; state vd;
                    transition first v accept C do assign log := log * 10 + 2 then vd;
                }
                state qdone;
                transition first q accept Halt if record(log + 50) == 99 then qdone;
            }
            state clock {
                entry; then t0; state t0; state t1; state gone;
                transition first t0 accept E then gone;
                transition first t0 accept after 1 [s] then t1;
            }
        }
        state gdone;
        transition first g accept Quit if record(log + 70) == 99 then gdone;
    }

    // Reentry invalidates a pending claimant while its activation restarts
    // a finite chain; a fresh Kill on the new activation is not a duplicate.
    state def Regen {
        attribute log : Integer := 0;
        entry; then p;
        state p {
            entry; then s0; state s0; state s1; state s2; state w;
            transition first s0 then s1;
            transition first s1 then s2;
            transition first s2 then w;
            transition first w accept Reset then p;
        }
        state stopped;
        transition first p accept Kill if record(log + 30) == 99 then stopped;
    }

    // Independent chain delays an ordinary claimant whose child offer is a
    // mixed signal (competitor at p); a later Kill is a second occurrence.
    state def Indep {
        attribute log : Integer := 0;
        entry; then g;
        state g parallel {
            state left {
                entry; then p;
                state p parallel {
                    state r1 {
                        entry; then w; state w; state d;
                        transition first w accept C do assign log := log * 10 + 2 then d;
                    }
                    state r2 {
                        entry; then z; state z; state zd;
                        transition first z accept Mix if record(1) == 2 then zd;
                    }
                }
                state halted; state other;
                transition first p accept Kill if record(log + 30) == 99 then halted;
                transition first p accept Mix if record(log + 40) == 99 then other;
            }
            state right {
                entry; then a; state a; state b1; state b2; state b3;
                transition first a accept X then b1;
                transition first b1 then b2;
                transition first b2 then b3;
            }
        }
    }
}
