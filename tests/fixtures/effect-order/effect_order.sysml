package EffectOrder {
    private import ScalarValues::*;

    calc def record { in value : Integer; return : Integer; }

    item def Go;
    item def Try;
    item def Halt;
    item def Finish;
    item def Stop;
    item def Pay { attribute v : Integer; }
    item def Ping { attribute v : Integer; }

    // Digits: 1 source leaf exit, 5 intermediate exit, 2 enclosing exit,
    // 3 effect, 4 target entry, 6 reentered leaf entry, 7 reentered
    // composite entry.

    state def MachineOwned {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry; then a;
            state a { exit assign trace := record(trace * 10 + 1); }
        }
        state t { entry assign trace := record(trace * 10 + 4); }
        transition first c.a accept Go
            do assign trace := record(trace * 10 + 3) then t;
    }

    state def CompositeOwned {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry; then a;
            state a { exit assign trace := record(trace * 10 + 1); }
            transition first a accept Go
                do assign trace := record(trace * 10 + 3) then t;
        }
        state t { entry assign trace := record(trace * 10 + 4); }
    }

    state def DeepMachine {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry; then d;
            state d {
                exit assign trace := record(trace * 10 + 5);
                entry; then a;
                state a { exit assign trace := record(trace * 10 + 1); }
            }
        }
        state t { entry assign trace := record(trace * 10 + 4); }
        transition first c.d.a accept Go
            do assign trace := record(trace * 10 + 3) then t;
    }

    state def DeepMiddle {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry; then d;
            state d {
                exit assign trace := record(trace * 10 + 5);
                entry; then a;
                state a { exit assign trace := record(trace * 10 + 1); }
            }
            transition first d.a accept Go
                do assign trace := record(trace * 10 + 3) then t;
        }
        state t { entry assign trace := record(trace * 10 + 4); }
    }

    state def DeepInner {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry; then d;
            state d {
                exit assign trace := record(trace * 10 + 5);
                entry; then a;
                state a { exit assign trace := record(trace * 10 + 1); }
                transition first a accept Go
                    do assign trace := record(trace * 10 + 3) then t;
            }
        }
        state t { entry assign trace := record(trace * 10 + 4); }
    }

    state def CompositeSource {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry; then d;
            state d {
                exit assign trace := record(trace * 10 + 5);
                entry; then a;
                state a { exit assign trace := record(trace * 10 + 1); }
            }
        }
        state t { entry assign trace := record(trace * 10 + 4); }
        transition first c.d accept Go
            do assign trace := record(trace * 10 + 3) then t;
    }

    state def ParentDeparture {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry; then a;
            state a { exit assign trace := record(trace * 10 + 1); }
        }
        state t { entry assign trace := record(trace * 10 + 4); }
        transition first c accept Go
            do assign trace := record(trace * 10 + 3) then t;
    }

    state def SelfDeclared {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry; then a;
            state a { exit assign trace := record(trace * 10 + 1); }
            transition first c accept Go
                do assign trace := record(trace * 10 + 3) then t;
        }
        state t { entry assign trace := record(trace * 10 + 4); }
    }

    state def Payload {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry; then a;
            state a { exit assign trace := record(trace * 10 + 1); }
            transition first a accept p : Pay
                do assign trace := record(trace * 10 + p.v) then t;
        }
        state t { entry assign trace := record(trace * 10 + 4); }
    }

    state def Guarded {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry; then a;
            state a { exit assign trace := record(trace * 10 + 1); }
            transition first a accept Try if record(trace + 8) == 7
                do assign trace := record(trace * 10 + 3) then t;
            transition first a accept Go if record(trace + 7) == 7
                do assign trace := record(trace * 10 + 3) then t;
        }
        state t { entry assign trace := record(trace * 10 + 4); }
    }

    state def AncestorMachine {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry assign trace := record(trace * 10 + 7); then a;
            state a { exit assign trace := record(trace * 10 + 1); }
        }
        transition first c.a accept Go
            do assign trace := record(trace * 10 + 3) then c;
    }

    state def AncestorOwned {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry assign trace := record(trace * 10 + 7); then a;
            state a { exit assign trace := record(trace * 10 + 1); }
            transition first a accept Go
                do assign trace := record(trace * 10 + 3) then c;
        }
    }

    state def SiblingMachine {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry; then a;
            state a { exit assign trace := record(trace * 10 + 1); }
            state b { entry assign trace := record(trace * 10 + 4); }
        }
        transition first c.a accept Go
            do assign trace := record(trace * 10 + 3) then c.b;
    }

    state def SiblingOwned {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry; then a;
            state a { exit assign trace := record(trace * 10 + 1); }
            state b { entry assign trace := record(trace * 10 + 4); }
            transition first a accept Go
                do assign trace := record(trace * 10 + 3) then b;
        }
    }

    state def Flat {
        attribute trace : Integer := 0;
        entry; then a;
        state a { exit assign trace := record(trace * 10 + 1); }
        state t { entry assign trace := record(trace * 10 + 4); }
        transition first a accept Go
            do assign trace := record(trace * 10 + 3) then t;
    }

    state def SelfMachine {
        attribute trace : Integer := 0;
        entry; then c;
        state c {
            exit assign trace := record(trace * 10 + 2);
            entry; then a;
            state a {
                entry assign trace := record(trace * 10 + 6);
                exit assign trace := record(trace * 10 + 1);
            }
        }
        transition first c.a accept Go
            do assign trace := record(trace * 10 + 3) then c.a;
    }

    state def SendOrder {
        attribute got1 : Integer := 0;
        attribute got2 : Integer := 0;
        port own;
        entry; then c;
        state c {
            exit send new Ping(v = 2) to own;
            entry; then a;
            state a;
            transition first a accept Go do send new Ping(v = 3) to own then t;
        }
        state t;
        state t2;
        state t3;
        transition first t accept p : Ping do assign got1 := p.v then t2;
        transition first t2 accept p : Ping do assign got2 := p.v then t3;
    }

    // Digits: 1 a exit, 2 r1 exit, 3 b exit, 4 r2 exit, 5 p exit,
    // 6 effect, 7 q entry.

    state def RegionOwned {
        attribute trace : Integer := 0;
        entry; then p;
        state p parallel {
            exit assign trace := record(trace * 10 + 5);
            state r1 {
                exit assign trace := record(trace * 10 + 2);
                entry; then a;
                state a { exit assign trace := record(trace * 10 + 1); }
                transition first a accept Finish then done;
            }
            state r2 {
                exit assign trace := record(trace * 10 + 4);
                entry; then b;
                state b { exit assign trace := record(trace * 10 + 3); }
                transition first b accept Halt
                    do assign trace := record(trace * 10 + 6) then q;
            }
        }
        state q { entry assign trace := record(trace * 10 + 7); }
        state stopped;
        transition first p accept Stop if record(trace + 90) == 0 then stopped;
    }

    state def RegionMachine {
        attribute trace : Integer := 0;
        entry; then p;
        state p parallel {
            exit assign trace := record(trace * 10 + 5);
            state r1 {
                exit assign trace := record(trace * 10 + 2);
                entry; then a;
                state a { exit assign trace := record(trace * 10 + 1); }
                transition first a accept Finish then done;
            }
            state r2 {
                exit assign trace := record(trace * 10 + 4);
                entry; then b;
                state b { exit assign trace := record(trace * 10 + 3); }
            }
        }
        state q { entry assign trace := record(trace * 10 + 7); }
        state stopped;
        transition first p.r2.b accept Halt
            do assign trace := record(trace * 10 + 6) then q;
        transition first p accept Stop if record(trace + 90) == 0 then stopped;
    }
}
