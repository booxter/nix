package dvdvideo

import (
	"context"
	"reflect"
	"strings"
	"testing"
)

type menuLabels struct {
	labels []string
}

func (reader menuLabels) ReadMenu(context.Context, MenuPage) ([]string, error) {
	return reader.labels, nil
}

const menuEvidence = `<lsdvd><menu><vts>1</vts><pgc>2</pgc><sector>356</sector>
<button><ix>1</ix><title>3</title><x_start>100</x_start><x_end>200</x_end><y_start>50</y_start><y_end>100</y_end></button>
<button><ix>2</ix><title>1</title><x_start>100</x_start><x_end>200</x_end><y_start>150</y_start><y_end>200</y_end></button>
</menu></lsdvd>`

func TestMenuLabelsFollowAuthoredButtonDestinations(t *testing.T) {
	t.Parallel()
	titles := []Title{{Number: 1}, {Number: 2}, {Number: 3}}
	err := readMenuLabels(context.Background(), menuLabels{[]string{"Part 1", "Part 2"}}, "/movie/VIDEO_TS", []byte(menuEvidence), titles)
	if err != nil {
		t.Fatal(err)
	}
	first := []MenuButton{{TitleSet: 1, PGC: 2, Number: 1, Label: "Part 1"}}
	second := []MenuButton{{TitleSet: 1, PGC: 2, Number: 2, Label: "Part 2"}}
	if !reflect.DeepEqual(titles[2].MenuButtons, first) || !reflect.DeepEqual(titles[0].MenuButtons, second) || len(titles[1].MenuButtons) != 0 {
		t.Fatalf("DVD menu label destinations: %+v", titles)
	}
	for _, title := range titles {
		if title.NextTitle != 0 {
			t.Fatal("menu choices were represented as automatic continuations")
		}
	}
}

func TestUnreadableMenuLabelsRemainUnknown(t *testing.T) {
	t.Parallel()
	titles := []Title{{Number: 1}, {Number: 2}, {Number: 3}}
	err := readMenuLabels(context.Background(), menuLabels{[]string{"", "Part 2"}}, "/movie/VIDEO_TS", []byte(menuEvidence), titles)
	if err != nil {
		t.Fatal(err)
	}
	if len(titles[2].MenuButtons) != 0 || len(titles[0].MenuButtons) != 1 {
		t.Fatalf("unreadable label was treated as evidence: %+v", titles)
	}
}

func TestMenuLabelsRejectInvalidTitleDestinations(t *testing.T) {
	t.Parallel()
	data := strings.Replace(menuEvidence, "<title>3</title>", "<title>4</title>", 1)
	err := readMenuLabels(context.Background(), menuLabels{[]string{"Part 1", "Part 2"}}, "/movie/VIDEO_TS", []byte(data), []Title{{Number: 1}, {Number: 2}, {Number: 3}})
	if err == nil {
		t.Fatal("accepted a menu destination outside the DVD title table")
	}
}
