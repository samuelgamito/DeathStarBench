package rate

import (
	"context"
	"errors"
	"google.golang.org/grpc/metadata"
	"reflect"
	"testing"
	"time"

	pb "github.com/delimitrou/DeathStarBench/tree/master/hotelReservation/services/rate/proto"
	"github.com/delimitrou/DeathStarBench/tree/master/hotelReservation/services/ratepilot"
)

type observation struct {
	id, event string
	occupied  int
}

func TestExecutionSlot(t *testing.T) {
	for _, tc := range []struct {
		name string
		err  error
	}{{"success", nil}, {"error", errors.New("handler error")}} {
		t.Run(tc.name, func(t *testing.T) {
			var events []observation
			slot := executionSlot{record: func(_ ratepilot.Attempt, id, event string, n int) { events = append(events, observation{id, event, n}) }}
			result := new(pb.Result)
			got, err := slot.run(context.Background(), nil, func(context.Context, *pb.Request) (*pb.Result, error) {
				if slot.released == nil {
					t.Fatal("handler ran without admission")
				}
				return result, tc.err
			})
			if got != result || err != tc.err || slot.released != nil {
				t.Fatalf("result=%v error=%v slot=%v", got, err, slot.released)
			}
			if len(events) != 3 {
				t.Fatal(events)
			}
			id := events[0].id
			if id == "" || !reflect.DeepEqual(events, []observation{{id, "arrival", 0}, {id, "admission", 1}, {id, "release", 0}}) {
				t.Fatal(events)
			}
		})
	}
}

func TestGetRatesCancelWhileWaiting(t *testing.T) {
	events := make(chan observation, 8)
	slot := &executionSlot{record: func(_ ratepilot.Attempt, id, event string, n int) { events <- observation{id, event, n} }}
	finish := make(chan struct{})
	done := make(chan struct{})
	go func() {
		defer close(done)
		slot.run(context.Background(), nil, func(context.Context, *pb.Request) (*pb.Result, error) { <-finish; return nil, nil })
	}()
	holder := <-events
	admitted := <-events
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	waiter := make(chan error, 1)
	go func() { _, err := (&Server{pilot: slot}).GetRates(ctx, nil); waiter <- err }()
	arrival := <-events
	cancel()
	if err := <-waiter; err != context.Canceled {
		t.Fatal(err)
	}
	canceled := <-events
	close(finish)
	<-done
	release := <-events
	if holder.id == arrival.id || holder.event != "arrival" || holder.occupied != 0 || admitted != (observation{holder.id, "admission", 1}) || arrival.event != "arrival" || arrival.occupied != 1 || canceled != (observation{arrival.id, "canceled", 1}) || release != (observation{holder.id, "release", 0}) || len(events) != 0 {
		t.Fatal(holder, admitted, arrival, canceled, release)
	}
}

func TestAttemptHandoff(t *testing.T) {
	type entry struct {
		a        ratepilot.Attempt
		event    string
		occupied int
	}
	events := make(chan entry, 8)
	slot := executionSlot{record: func(a ratepilot.Attempt, _ string, event string, n int) { events <- entry{a, event, n} }}
	first := ratepilot.Attempt{LogicalID: "search", ID: "first", Number: 1}
	second := ratepilot.Attempt{LogicalID: "search", ID: "second", Number: 2}
	start := func(a ratepilot.Attempt, wait <-chan struct{}) context.CancelFunc {
		md, _ := metadata.FromOutgoingContext(a.Outgoing(context.Background()))
		ctx, cancel := context.WithCancel(metadata.NewIncomingContext(context.Background(), md))
		go slot.run(ctx, nil, func(context.Context, *pb.Request) (*pb.Result, error) {
			if wait != nil {
				<-wait
			}
			return nil, nil
		})
		return cancel
	}
	expect := func(want entry) {
		t.Helper()
		if got := <-events; got != want {
			t.Fatalf("got %+v want %+v", got, want)
		}
	}
	finish := make(chan struct{})
	cancel := start(first, finish)
	expect(entry{first, "arrival", 0})
	expect(entry{first, "admission", 1})
	cancel()
	stop := start(second, nil)
	defer stop()
	expect(entry{second, "arrival", 1})
	close(finish)
	expect(entry{first, "release", 0})
	expect(entry{second, "admission", 1})
	expect(entry{second, "release", 0})
}

func TestSyntheticHoldAfterAdmission(t *testing.T) {
	a := ratepilot.Attempt{LogicalID: "search", ID: "first", Number: 1}
	md, _ := metadata.FromOutgoingContext(a.Outgoing(context.Background()))
	ctx, cancel := context.WithCancel(metadata.NewIncomingContext(context.Background(), md))
	defer cancel()
	var admitted time.Time
	slot := executionSlot{firstHold: 5 * time.Millisecond, record: func(_ ratepilot.Attempt, _ string, event string, _ int) {
		if event == "admission" {
			admitted = time.Now()
			cancel()
		}
	}}
	_, err := slot.run(ctx, nil, func(context.Context, *pb.Request) (*pb.Result, error) {
		t.Fatal("canceled fixture reached dependencies")
		return nil, nil
	})
	if err != context.Canceled || admitted.IsZero() || time.Since(admitted) < slot.firstHold || slot.released != nil {
		t.Fatal(err, admitted, slot.released)
	}
}
