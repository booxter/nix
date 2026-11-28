package dvdvideo

import (
	"bytes"
	"context"
	"encoding/xml"
	"fmt"
	"image"
	"image/color"
	"image/draw"
	"image/png"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"unicode/utf8"

	"github.com/booxter/nix-config/media-repair/internal/commanddiagnostics"
	textlanguage "golang.org/x/text/language"
)

// MenuButton describes a label read from the button that launches this title.
// It establishes a menu choice, independently of automatic title continuation.
type MenuButton struct {
	TitleSet int
	PGC      int
	Number   int
	Label    string
}

type MenuPage struct {
	Path     string
	Sector   int64
	Language string
	Buttons  []image.Rectangle
}

type MenuReader interface {
	ReadMenu(context.Context, MenuPage) ([]string, error)
}

type MenuOCR struct {
	FFmpeg    string
	Tesseract string
}

type menuXML struct {
	TitleSet int         `xml:"vts"`
	PGC      int         `xml:"pgc"`
	Sector   int64       `xml:"sector"`
	Language string      `xml:"langcode"`
	Buttons  []buttonXML `xml:"button"`
}

type buttonXML struct {
	Number int `xml:"ix"`
	Title  int `xml:"title"`
	XStart int `xml:"x_start"`
	XEnd   int `xml:"x_end"`
	YStart int `xml:"y_start"`
	YEnd   int `xml:"y_end"`
}

func readMenuLabels(ctx context.Context, reader MenuReader, directory string, data []byte, titles []Title) error {
	var disc struct {
		Menus []menuXML `xml:"menu"`
	}
	if err := xml.Unmarshal(data, &disc); err != nil {
		return err
	}
	if len(disc.Menus) > 32 {
		return fmt.Errorf("too many DVD menus")
	}
	for _, menu := range disc.Menus {
		if menu.TitleSet < 0 || menu.TitleSet > 99 || menu.PGC < 1 || menu.PGC > 65535 ||
			menu.Sector < 0 || menu.Sector > 0xffffffff || len(menu.Buttons) > 36 {
			return fmt.Errorf("DVD menu has invalid navigation metadata")
		}
		name := "VIDEO_TS.VOB"
		if menu.TitleSet != 0 {
			name = fmt.Sprintf("VTS_%02d_0.VOB", menu.TitleSet)
		}
		page := MenuPage{Path: filepath.Join(directory, name), Sector: menu.Sector, Language: menu.Language}
		for _, button := range menu.Buttons {
			if button.Number < 1 || button.Number > 36 || button.Title < 1 || button.Title > len(titles) ||
				button.XStart < 0 || button.XStart >= button.XEnd || button.XEnd >= 720 ||
				button.YStart < 0 || button.YStart >= button.YEnd || button.YEnd >= 576 {
				return fmt.Errorf("DVD menu has an invalid title button")
			}
			page.Buttons = append(page.Buttons, image.Rect(button.XStart, button.YStart, button.XEnd+1, button.YEnd+1))
		}
		labels, err := reader.ReadMenu(ctx, page)
		if err != nil {
			return err
		}
		if len(labels) != len(menu.Buttons) {
			return fmt.Errorf("DVD menu labels do not match its buttons")
		}
		for index, label := range labels {
			if label == "" {
				continue
			}
			button := menu.Buttons[index]
			title := &titles[button.Title-1]
			title.MenuButtons = append(title.MenuButtons, MenuButton{
				TitleSet: menu.TitleSet, PGC: menu.PGC, Number: button.Number, Label: label,
			})
		}
	}
	return nil
}

func (reader MenuOCR) ReadMenu(ctx context.Context, page MenuPage) ([]string, error) {
	if !filepath.IsAbs(reader.FFmpeg) || !filepath.IsAbs(reader.Tesseract) {
		return nil, fmt.Errorf("DVD menu executables must be absolute")
	}
	frame, err := menuCommand(ctx, reader.FFmpeg, nil, 4<<20,
		"-v", "error", "-skip_initial_bytes", strconv.FormatInt(page.Sector*2048, 10),
		"-i", page.Path, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "pipe:1",
	)
	if err != nil {
		return nil, err
	}
	configuration, err := png.DecodeConfig(bytes.NewReader(frame))
	if err != nil || configuration.Width > 720 || configuration.Height > 576 {
		return nil, fmt.Errorf("invalid DVD menu image")
	}
	menu, err := png.Decode(bytes.NewReader(frame))
	if err != nil {
		return nil, fmt.Errorf("decode DVD menu image: %w", err)
	}
	labels := make([]string, 0, len(page.Buttons))
	ocrLanguage, err := reader.menuLanguage(ctx, page.Language)
	if err != nil {
		return nil, err
	}
	for _, bounds := range page.Buttons {
		if !bounds.In(menu.Bounds()) || bounds.Empty() {
			return nil, fmt.Errorf("DVD button is outside its menu image")
		}
		label, err := reader.readButton(ctx, menu, bounds, ocrLanguage)
		if err != nil {
			return nil, err
		}
		labels = append(labels, label)
	}
	return labels, nil
}

func (reader MenuOCR) menuLanguage(ctx context.Context, code string) (string, error) {
	if code == "" || code == "en" {
		return "eng", nil
	}
	tag, err := textlanguage.Parse(code)
	if err != nil {
		return "eng", nil
	}
	base, _ := tag.Base()
	available, err := menuCommand(ctx, reader.Tesseract, nil, 4096, "--list-langs")
	if err != nil {
		return "", err
	}
	for _, candidate := range strings.Fields(string(available)) {
		if candidate == base.ISO3() {
			return candidate + "+eng", nil
		}
	}
	return "eng", nil
}

func (reader MenuOCR) readButton(ctx context.Context, menu image.Image, bounds image.Rectangle, ocrLanguage string) (string, error) {
	var input bytes.Buffer
	if err := png.Encode(&input, buttonImage(menu, bounds)); err != nil {
		return "", err
	}
	// Sparse text detection and Sauvola thresholding preserve narrow part
	// numbers on the uneven backgrounds used by authored DVD menus.
	text, err := menuCommand(ctx, reader.Tesseract, input.Bytes(), 4096,
		"stdin", "stdout", "-l", ocrLanguage, "--psm", "12",
		"-c", "thresholding_method=2",
	)
	if err != nil {
		return "", err
	}
	label := strings.Join(strings.Fields(string(text)), " ")
	if !utf8.ValidString(label) || utf8.RuneCountInString(label) > 512 {
		return "", fmt.Errorf("DVD menu label exceeds text limits")
	}
	return label, nil
}

func buttonImage(menu image.Image, bounds image.Rectangle) *image.Gray {
	// Authored click regions can clip the edges of slanted lettering. Include
	// a small margin, then isolate and enlarge the label for OCR.
	bounds = bounds.Inset(-8).Intersect(menu.Bounds())
	gray := image.NewGray(image.Rect(0, 0, bounds.Dx(), bounds.Dy()))
	draw.Draw(gray, gray.Bounds(), menu, bounds.Min, draw.Src)
	var brightness int
	for _, value := range gray.Pix {
		brightness += int(value)
	}
	// Normalize white lettering on dark menus to dark text on white. A white
	// OCR border otherwise defeats Tesseract's automatic polarity detection.
	invert := brightness < 128*len(gray.Pix)

	const border = 12
	const scale = 3
	crop := image.NewGray(image.Rect(0, 0, scale*bounds.Dx()+2*border, scale*bounds.Dy()+2*border))
	draw.Draw(crop, crop.Bounds(), image.White, image.Point{}, draw.Src)
	for y := 0; y < scale*bounds.Dy(); y++ {
		for x := 0; x < scale*bounds.Dx(); x++ {
			pixel := gray.GrayAt(x/scale, y/scale)
			if invert {
				pixel = color.Gray{Y: 255 - pixel.Y}
			}
			crop.SetGray(border+x, border+y, pixel)
		}
	}
	return crop
}

func menuCommand(ctx context.Context, executable string, input []byte, limit int, args ...string) ([]byte, error) {
	var output bytes.Buffer
	command := exec.CommandContext(ctx, executable, args...)
	command.Stdin = bytes.NewReader(input)
	command.Stdout = &limitedWriter{buffer: &output, limit: limit}
	diagnostics := commanddiagnostics.NewRecorder()
	command.Stderr = diagnostics
	if err := command.Run(); err != nil {
		return nil, fmt.Errorf("read DVD menu: %w", commanddiagnostics.Attach(err, diagnostics.Diagnostics()))
	}
	return output.Bytes(), nil
}
