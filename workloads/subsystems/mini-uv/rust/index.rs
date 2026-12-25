use super::semver::{Interval, Version};
use std::ops::Range;

#[derive(Clone, Copy)]
pub(super) struct Span {
    pub start: u32,
    pub end: u32,
}

impl Span {
    pub fn get(self, input: &[u8]) -> &[u8] {
        &input[self.start as usize..self.end as usize]
    }
    pub fn range(self) -> Range<usize> {
        self.start as usize..self.end as usize
    }
}

#[derive(Clone, Copy)]
pub(super) struct Edge {
    name: Span,
    req: Span,
    pub pkg: u32,
    pub allowed: u64,
}

pub(super) struct Release {
    pub text: Span,
    version: Version,
    pub edges: Span,
}

pub(super) struct Package {
    pub name: Span,
    pub releases: Span,
    // Bit zero means "not installed"; each following bit is a stable release.
    pub universe: u64,
}

pub(super) struct Project {
    pub name: Span,
    pub version: Span,
    pub edges: Span,
}

pub(super) struct Index {
    pub packages: Vec<Package>,
    pub releases: Vec<Release>,
    pub edges: Vec<Edge>,
    pub projects: Vec<Project>,
}

struct Reader<'a> {
    input: &'a [u8],
    pos: usize,
}

impl Reader<'_> {
    fn eat(&mut self, want: u8) -> bool {
        if self.input.get(self.pos) == Some(&want) {
            self.pos += 1;
            true
        } else {
            false
        }
    }

    fn need(&mut self, want: u8) -> Result<(), ()> {
        if self.eat(want) {
            Ok(())
        } else {
            Err(())
        }
    }

    fn token(&mut self, valid: impl Fn(u8) -> bool) -> Result<Span, ()> {
        self.need(b'"')?;
        let start = self.pos;
        let tail = &self.input[start..];
        for (len, &b) in tail.iter().enumerate() {
            if b == b'"' {
                if len == 0 {
                    return Err(());
                }
                let end = start + len;
                self.pos = end + 1;
                return Ok(Span {
                    start: start as u32,
                    end: end as u32,
                });
            }
            if !valid(b) {
                return Err(());
            }
        }
        Err(())
    }

    fn name(&mut self) -> Result<Span, ()> {
        self.token(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-')
    }

    fn text(&mut self) -> Result<Span, ()> {
        self.token(|c| (33..=126).contains(&c) && c != b'\\')
    }

    fn dependencies(&mut self, db: &mut Index, owner: Option<Span>) -> Result<Span, ()> {
        let start = db.edges.len();
        self.need(b'[')?;
        while !self.eat(b']') {
            if db.edges.len() > start {
                self.need(b',')?;
            }
            self.need(b'[')?;
            let name = self.name()?;
            if owner.is_some_and(|o| o.get(self.input) == name.get(self.input))
                || (db.edges.len() > start
                    && db.edges.last().ok_or(())?.name.get(self.input) >= name.get(self.input))
            {
                return Err(());
            }
            self.need(b',')?;
            let req = self.text()?;
            self.need(b']')?;
            db.edges.push(Edge {
                name,
                req,
                pkg: 0,
                allowed: 0,
            });
        }
        Ok(Span {
            start: start as u32,
            end: db.edges.len() as u32,
        })
    }

    fn package(&mut self, db: &mut Index) -> Result<(), ()> {
        self.need(b'[')?;
        let name = self.name()?;
        if db
            .packages
            .last()
            .is_some_and(|p| p.name.get(self.input) >= name.get(self.input))
        {
            return Err(());
        }
        self.need(b',')?;
        self.need(b'[')?;
        let start = db.releases.len();
        while !self.eat(b']') {
            if db.releases.len() - start >= 62 {
                return Err(());
            }
            if db.releases.len() > start {
                self.need(b',')?;
            }
            self.need(b'[')?;
            let text = self.text()?;
            let version = Version::parse(text.get(self.input))?;
            if db.releases.len() > start && db.releases.last().ok_or(())?.version >= version {
                return Err(());
            }
            self.need(b',')?;
            let edges = self.dependencies(db, Some(name))?;
            self.need(b']')?;
            db.releases.push(Release {
                text,
                version,
                edges,
            });
        }
        self.need(b']')?;
        let end = db.releases.len();
        if start == end {
            return Err(());
        }
        let releases = Span {
            start: start as u32,
            end: end as u32,
        };
        let universe = (2u64 << (end - start)) - 1;
        db.packages.push(Package {
            name,
            releases,
            universe,
        });
        Ok(())
    }

    fn project(&mut self, db: &mut Index) -> Result<(), ()> {
        self.need(b'[')?;
        let name = self.name()?;
        self.need(b',')?;
        let version = self.text()?;
        Version::parse(version.get(self.input))?;
        self.need(b',')?;
        let edges = self.dependencies(db, None)?;
        self.need(b']')?;
        db.projects.push(Project {
            name,
            version,
            edges,
        });
        Ok(())
    }
}

impl Index {
    fn link_span(
        packages: &[Package],
        releases: &[Release],
        edges: &mut [Edge],
        input: &[u8],
        deps: Span,
    ) -> Result<(), ()> {
        let mut low_bound = 0usize;
        let npkgs = packages.len();
        for edge in &mut edges[deps.range()] {
            let name = edge.name.get(input);
            let mut low = low_bound;
            let mut high = npkgs;
            while low < high {
                let middle = low + (high - low) / 2;
                if packages[middle].name.get(input) < name {
                    low = middle + 1;
                } else {
                    high = middle;
                }
            }
            let p = packages.get(low).ok_or(())?;
            if p.name.get(input) != name {
                return Err(());
            }
            edge.pkg = low as u32;
            low_bound = low + 1;
            let req = edge.req.get(input);
            if req == b"*" {
                edge.allowed = p.universe ^ 1;
                continue;
            }
            let interval = Interval::parse(req)?;
            let mut mask = 0u64;
            for (offset, rel) in releases[p.releases.range()].iter().enumerate() {
                let v = rel.version;
                if v >= interval.hi {
                    break;
                }
                if v >= interval.lo {
                    mask |= 2u64 << offset;
                }
            }
            edge.allowed = mask;
        }
        Ok(())
    }

    pub fn parse(input: &[u8]) -> Result<Self, ()> {
        if input.len() > u32::MAX as usize {
            return Err(());
        }
        let mut r = Reader { input, pos: 0 };
        r.need(b'[')?;
        r.need(b'[')?;
        let budget = input.len().min(24 << 20);
        let mut db = Self {
            packages: Vec::with_capacity(budget / 512),
            releases: Vec::with_capacity(budget / 96),
            edges: Vec::with_capacity(budget / 24),
            projects: Vec::new(),
        };
        while !r.eat(b']') {
            if !db.packages.is_empty() {
                r.need(b',')?;
            }
            r.package(&mut db)?;
        }
        r.need(b',')?;
        r.need(b'[')?;
        while !r.eat(b']') {
            if !db.projects.is_empty() {
                r.need(b',')?;
            }
            r.project(&mut db)?;
        }
        r.need(b']')?;
        if r.pos != input.len() || db.packages.is_empty() || db.projects.is_empty() {
            return Err(());
        }
        // Link forward references only after all names and versions are known.
        for r in &db.releases {
            Self::link_span(&db.packages, &db.releases, &mut db.edges, input, r.edges)?;
        }
        for p in &db.projects {
            Self::link_span(&db.packages, &db.releases, &mut db.edges, input, p.edges)?;
        }
        Ok(db)
    }
}
