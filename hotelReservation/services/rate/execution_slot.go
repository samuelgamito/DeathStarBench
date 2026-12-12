package rate

import (
	"context"
	"sync"
	"time"

	pb "github.com/delimitrou/DeathStarBench/tree/master/hotelReservation/services/rate/proto"
	"github.com/google/uuid"
	"github.com/rs/zerolog/log"
)

// A non-nil channel is the occupied slot. Closing it wakes waiters to compete again.
type executionSlot struct {
	mu       sync.Mutex
	released chan struct{}
	record   func(string, string, int)
}

func logSlotEvent(id, event string, occupied int) {
	log.Log().Str("call_id", id).Str("event", event).Int("occupancy", occupied).
		Str("event_time", time.Now().UTC().Format(time.RFC3339Nano)).Msg("Rate.GetRates experimental slot")
}

// emit samples the actual slot under the same lock that orders its transitions.
func (s *executionSlot) emit(id, event string) {
	occupied := 0
	if s.released != nil {
		occupied = 1
	}
	s.record(id, event, occupied)
}

func (s *executionSlot) run(ctx context.Context, req *pb.Request, handle func(context.Context, *pb.Request) (*pb.Result, error)) (*pb.Result, error) {
	id := uuid.New().String()
	s.mu.Lock()
	s.emit(id, "arrival")
	for {
		if err := ctx.Err(); err != nil {
			s.emit(id, "canceled")
			s.mu.Unlock()
			return nil, err
		}
		if s.released == nil {
			break
		}
		released := s.released
		s.mu.Unlock()
		select {
		case <-ctx.Done():
		case <-released:
		}
		s.mu.Lock()
	}
	s.released = make(chan struct{})
	s.emit(id, "admission")
	s.mu.Unlock()
	defer func() {
		s.mu.Lock()
		close(s.released)
		s.released = nil
		s.emit(id, "release")
		s.mu.Unlock()
	}()
	return handle(ctx, req)
}
